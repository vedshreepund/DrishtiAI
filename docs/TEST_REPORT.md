# Test report — integration/drishtiai-full-stack

Run on 20 December 2026 in a Linux cloud workspace (Node.js 22.23, Python 3.13 with the pinned requirements, FFmpeg with libx264/drawtext, Google Chrome for Playwright). Every result below was produced by the commands shown; nothing is copied from earlier runs of other branches.

## Environment limits

| Not available here | Consequence |
|---|---|
| AWS credentials | S3, DynamoDB, Cognito, Transcribe, Polly, Step Functions, Fargate, CloudFront, the EC2 host and `cdk deploy` were **not exercised**. Backend runs used mock AWS mode. |
| Gemini API key | Uploaded-video analysis and the video tutor ran against a **Gemini test double** (outputs marked `[TEST DOUBLE]`). The real Gemini adapters are the pipeline's, which its author live-tested for YouTube (`ai/docs/evidence`), but the Files-API upload path added here has **not** been run against Gemini. |
| Docker Hub access | No image was built. Dockerfiles were checked with `docker compose config` and by installing `requirements-service.txt` into a clean venv and starting `server.py` from the image's file layout. |
| Google Fonts access | `next build` was run with the three `next/font/google` imports stubbed (temporary, reverted); production builds with internet access use the real fonts. |
| PowerShell | `.ps1` scripts were not executed or syntax-checked. |
| Screen reader | No manual screen-reader test was performed. |

## Static checks and builds

| Command | Result |
|---|---|
| `npm --prefix backend run typecheck` / `build` | pass / pass |
| `npm --prefix workers/video-worker run typecheck` / `build` | pass / pass |
| `npm --prefix frontend run typecheck` / `lint` | pass / 0 problems |
| `next build` (fonts stubbed) with default env and with `NEXT_PUBLIC_API_URL=/api NEXT_PUBLIC_LESSON_API=` | pass, 14 routes |
| `python -m compileall pipeline video_service server.py live_bridge.py` | pass |
| `npx tsc --noEmit` + `npx cdk synth --context env=development` | pass, 6 stacks |
| Rendered host user data and `start.sh`: `bash -n`; host compose: `docker compose config` | pass |
| `docker compose config` (root, all profiles) | pass |
| `bash -n scripts/aws/*.sh scripts/e2e/*.sh` | pass |
| Secret scan over all commits of all branches | no findings |

## Unit and service tests

| Suite | Command | Result |
|---|---|---|
| Backend | `npm --prefix backend test` | 13/13 pass |
| Worker | `npm --prefix workers/video-worker test` | 6/6 pass (3 existing, 3 new: transcription handshake, permanent vs retryable errors, content types) |
| Frontend unit | `npm --prefix frontend run test:unit` | 6/6 pass (4 existing, 2 new) |
| AI (pipeline + service) | `python -m unittest discover -s ai/tests` with `requirements-live.txt` | 295/295 pass (276 pipeline/lesson, including the 6 local pipeline commits added later, + 19 `test_video_service.py`); API and failure E2E re-run after adding them: pass |

Baseline before any change on the merged branch: backend 13/13, worker 3/3, frontend 4/4, AI 268/268 (2 errors without `numpy`, see TROUBLESHOOTING).

## End-to-end (running services, Gemini test double)

Stack: backend (`tsx src/server.ts`, mock auth, mock AWS, `USE_MOCK_AI=false`) -> real AI service over HTTP with `X-API-Key` (`scripts/e2e/ai_with_test_double.py`) -> real storage read through the backend, real FFprobe, real pipeline window planning/alignment/review/gap classification/scheduling, contract validation in both services. Test video: `scripts/e2e/make-test-video.sh` (24 s, equation slide from 2 s, labelled graph from 12 s, tone track).

### API journey — `node tests/integration/upload-to-descriptions.e2e.mjs /tmp/test-lesson.mp4`

```
[0.2s] registered two users
[0.2s] uploaded 238559 bytes as vid_a5b3131760244bc09742a948061b453a
[0.2s] processing job created job_3e701944d85749d1b6a89ec872967f2f
[0.2s] stage queued
[1.2s] stage completed
[1.2s] descriptions 2s equation [pause_video] audio=failed | 12s graph [pause_video] audio=failed
[1.2s] transcript provider mock
[1.2s] tutor {"conversation":{...}}
[1.3s] cross-user access denied
[1.3s] deleted; E2E PASSED
```

Asserted: duplicate `complete-upload` reuses the job; status reaches `completed`; `analysisProvider = {gemini, automatic}`; every description within 0–24.5 s, `confidence: null`, `reviewState: automatic`, marked `[TEST DOUBLE]`; the graph description is not before 12 s; transcript readable; tutor answers; a second user gets 403 on the video, descriptions and transcript and cannot use the tutor on it; delete returns 404 afterwards. `audio=failed` is expected: mock AWS has no Polly, the player uses browser speech.

### Failure paths — `node tests/integration/failure-scenarios.e2e.mjs`

```
unsupported type and oversize rejected
corrupt video failed with VIDEO_UNREADABLE - The file is not a readable video (corrupt or unsupported codec).
retry accepted with status 200
FAILURE SCENARIOS PASSED
```

Also asserted: 401 without/with a bad token; no stack trace in the job message.

### Browser — `E2E_FULL_STACK=1 E2E_VIDEO=… npx playwright test` (Chrome)

5/5 pass: 3 public-route tests, the historical lessons test, and the new full journey: register -> axe scan of the dashboard (WCAG 2.0/2.1/2.2 A/AA tags: 0 violations) -> upload through the UI -> provenance note -> keyboard tab navigation (arrow keys) -> play: the lesson pauses at the 2 s equation cue, resumes by itself, the cue is spoken once -> jumping to the 12 s cue plays it once -> axe scan of the workspace (0 violations) -> tutor answer. Speech synthesis is replaced in the page by a recorder that "speaks" for 1.5 s, because headless Chrome has no voices; the synchronisation logic is the real one.

## Bugs found by these tests and fixed

| Found by | Bug |
|---|---|
| API E2E | Transcript segments past the end of the video crashed gap scheduling (`SilenceInterval` validation) |
| Browser E2E | A description was spoken twice when its audio file was broken |
| Browser E2E (axe) | Toast text 4.25:1 and status badge 4.47:1 contrast; workspace tabs without `tabpanel`/`aria-controls` |
| Browser E2E | Jumping to a cue's timestamp never played it |
| Failure E2E | Job error message was "External AI service responded with HTTP 422" |

## Not tested (and why)

| Area | Status |
|---|---|
| Real Gemini analysis of an uploaded file, real tutor answers | Implemented; needs `GEMINI_API_KEY` (AWS guide, Step 7 and Step 8) |
| Amazon Transcribe, Polly, S3 presigned uploads, DynamoDB, Cognito | Existing develop code + new transcription endpoint; unit/mocked only |
| Video worker end to end (S3 download, upload of frames, Step Functions) | Processors unit-tested; full run needs AWS |
| Multipart upload, upload interruption, worker interruption, queue/database/storage outages | Not exercised |
| MOV and WebM files | Content-type mapping unit-tested; no real files processed |
| Docker images, CDK deployment, CloudFront/nginx routing, IAM permissions | Synthesized and syntax-checked only |
| GitHub Actions workflows | YAML parsed; not run on GitHub |
| Manual screen reader, mobile layouts | Not performed |
