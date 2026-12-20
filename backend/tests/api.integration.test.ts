import { after, before, beforeEach, describe, it } from "node:test";
import assert from "node:assert/strict";
import type { Server } from "node:http";
import type { AddressInfo } from "node:net";

process.env.INTERNAL_API_KEY = "test-worker-key";
process.env.NODE_ENV = "test";
process.env.APP_ENV = "test";
process.env.AUTH_MODE = "mock";
process.env.USE_MOCK_AWS = "true";
process.env.USE_MOCK_AI = "true";

import { createApp } from "../src/app";
import { resetConfigCache } from "../src/config/env";
import { memoryStore } from "../src/repositories/memory.store";
import { processAnalysisAndSynthesize } from "../src/services/pipeline.service";

let server: Server;
let baseUrl: string;

async function apiFetch(path: string, init?: RequestInit) {
  const res = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
  });
  const body = (await res.json().catch(() => null)) as Record<string, unknown> | null;
  return { status: res.status, body };
}

describe("DrishtiAI REST API integration", () => {
  before(async () => {
    resetConfigCache();
    const app = createApp();
    server = app.listen(0);
    await new Promise<void>((resolve) => server.once("listening", resolve));
    const addr = server.address() as AddressInfo;
    baseUrl = `http://127.0.0.1:${addr.port}/api`;
  });

  after(async () => {
    await new Promise<void>((resolve) => server.close(() => resolve()));
  });

  beforeEach(() => {
    memoryStore.clear();
  });

  it("authenticates worker callbacks before validating the payload", async () => {
    for (const route of ["progress", "transcription", "analyze-and-synthesize"]) {
      const path = "/internal/pipeline/" + route;
      const post = (key: string) => apiFetch(path, {
        method: "POST", body: "{}", headers: { "x-internal-api-key": key },
      });
      assert.equal((await post("")).status, 401);
      assert.equal((await post("t\u00e9st-worker-key")).status, 401);
      assert.equal((await post("test-worker-key")).status, 400);
    }
  });

  it("returns health status with mode indicators", async () => {
    const res = await apiFetch("/health");
    assert.equal(res.status, 200);
    assert.equal(res.body?.success, true);
  });

  it("rejects unauthenticated access to protected routes", async () => {
    const res = await apiFetch("/videos");
    assert.equal(res.status, 401);
  });

  it("completes full register -> upload -> verify -> analyze -> tutor -> delete flow with ownership enforcement", async () => {
    // 1. Register user A
    const regA = await apiFetch("/auth/register", {
      method: "POST",
      body: JSON.stringify({ name: "Alice Learner", email: "alice@example.com", password: "Password1" }),
    });
    assert.equal(regA.status, 201);

    const loginA = await apiFetch("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: "alice@example.com", password: "Password1" }),
    });
    assert.equal(loginA.status, 200);
    const tokenA = (loginA.body?.data as { accessToken: string }).accessToken;

    // 2. Register user B to test cross-user isolation
    await apiFetch("/auth/register", {
      method: "POST",
      body: JSON.stringify({ name: "Bob User", email: "bob@example.com", password: "Password1" }),
    });
    const loginB = await apiFetch("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: "bob@example.com", password: "Password1" }),
    });
    const tokenB = (loginB.body?.data as { accessToken: string }).accessToken;

    // 3. Request presigned upload URL
    const uploadReq = await apiFetch("/videos/upload-url", {
      method: "POST",
      headers: { Authorization: `Bearer ${tokenA}` },
      body: JSON.stringify({
        filename: "kinematics_lecture.mp4",
        contentType: "video/mp4",
        fileSize: 1024,
        title: "Kinematics Lecture",
        topic: "Physics",
      }),
    });
    assert.equal(uploadReq.status, 201);
    const { videoId, objectKey } = uploadReq.body?.data as { videoId: string; objectKey: string };
    assert.match(objectKey, /^uploads\/test\/usr_[a-f0-9]+\/vid_[a-f0-9]+\/original\.mp4$/);

    // 4. Attempting complete-upload before object exists fails
    const prematureComplete = await apiFetch(`/videos/${videoId}/complete-upload`, {
      method: "POST",
      headers: { Authorization: `Bearer ${tokenA}` },
      body: JSON.stringify({}),
    });
    assert.equal(prematureComplete.status, 400);

    // 5. Simulate upload into mock S3 store
    memoryStore.s3Objects.set(objectKey, {
      body: Buffer.from("fake-mp4-bytes"),
      contentType: "video/mp4",
      size: 14,
    });

    // 6. Complete upload & create job
    const completed = await apiFetch(`/videos/${videoId}/complete-upload`, {
      method: "POST",
      headers: { Authorization: `Bearer ${tokenA}` },
      body: JSON.stringify({}),
    });
    assert.equal(completed.status, 200);
    const jobId = (completed.body?.data as { job: { jobId: string } }).job.jobId;

    // 7. Enforce ownership: Bob cannot view or delete Alice's video
    const bobGet = await apiFetch(`/videos/${videoId}`, {
      headers: { Authorization: `Bearer ${tokenB}` },
    });
    assert.equal(bobGet.status, 403);

    const bobDelete = await apiFetch(`/videos/${videoId}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${tokenB}` },
    });
    assert.equal(bobDelete.status, 403);

    // 8. Run analysis boundary + Polly synthesis directly
    const pipeline = await processAnalysisAndSynthesize({
      jobId,
      videoId,
      manifest: {
        schemaVersion: "1.1",
        jobId,
        videoId,
        duration: 120,
        source: { objectKey: "ignored-by-backend.mp4", contentType: "video/mp4" },
        language: "en-US",
        transcriptObjectKey: "processed/test/transcript.json",
        frames: [{ timestamp: 12.5, objectKey: "processed/test/f1.jpg", frameIndex: 0 }],
        analysisConfig: { detectVisualGaps: true, generateDescriptions: true, confidenceThreshold: 0.75 },
      },
    });
    assert.equal(pipeline.descriptionCount, 2); // 3rd fixture item has requiresDescription: false
    assert.equal(pipeline.synthesizedCount, 0, "mock AWS mode must not claim Polly audio exists");

    // 8b. A duplicate analysis callback must not re-run analysis or synthesis
    const duplicate = await processAnalysisAndSynthesize({
      jobId,
      videoId,
      manifest: {
        schemaVersion: "1.1",
        jobId,
        videoId,
        duration: 120,
        language: "en-US",
        transcriptObjectKey: "processed/test/transcript.json",
        source: { objectKey: "ignored-by-backend.mp4", contentType: "video/mp4" },
        frames: [],
        analysisConfig: { detectVisualGaps: true, generateDescriptions: true, confidenceThreshold: 0.75 },
      },
    });
    assert.equal(duplicate.synthesizedCount, 0);
    assert.equal(duplicate.descriptionCount, 2);

    // 9. Fetch descriptions (only accepted descriptions returned)
    const descs = await apiFetch(`/videos/${videoId}/descriptions`, {
      headers: { Authorization: `Bearer ${tokenA}` },
    });
    assert.equal(descs.status, 200);
    assert.equal((descs.body?.data as { count: number }).count, 2);

    // 10. Ask tutor proxy & persist conversation
    const tutorRes = await apiFetch("/tutor/ask", {
      method: "POST",
      headers: { Authorization: `Bearer ${tokenA}` },
      body: JSON.stringify({
        videoId,
        question: "What does the graph show?",
        currentTimestamp: 45.5,
      }),
    });
    assert.equal(tutorRes.status, 200);
    const convId = (tutorRes.body?.data as { conversation: { conversationId: string } }).conversation
      .conversationId;

    // 11. List conversations
    const convs = await apiFetch(`/tutor/conversations?videoId=${videoId}`, {
      headers: { Authorization: `Bearer ${tokenA}` },
    });
    assert.equal(convs.status, 200);
    assert.equal((convs.body?.data as { items: unknown[] }).items.length, 1);

    // 12. Preferences update
    const prefRes = await apiFetch("/users/me/preferences", {
      method: "PATCH",
      headers: { Authorization: `Bearer ${tokenA}` },
      body: JSON.stringify({ voiceId: "Aditi", speechRate: 1.2 }),
    });
    assert.equal(prefRes.status, 200);
    assert.equal((prefRes.body?.data as { preferences: { voiceId: string } }).preferences.voiceId, "Aditi");

    // 13. Delete conversation & video
    const delConv = await apiFetch(`/tutor/conversations/${convId}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${tokenA}` },
    });
    assert.equal(delConv.status, 200);

    const delVideo = await apiFetch(`/videos/${videoId}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${tokenA}` },
    });
    assert.equal(delVideo.status, 200);
    assert.equal(memoryStore.s3Objects.has(objectKey), false);
  });
});
