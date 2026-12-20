import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import path from "node:path";

/**
 * Full browser journey against a running stack (frontend + backend + AI service).
 * Enabled with E2E_FULL_STACK=1 and E2E_VIDEO=/path/to/lesson.mp4
 * (build one with scripts/e2e/make-test-video.sh). See docs/LOCAL_DEVELOPMENT.md.
 */
type Violation = { id: string; nodes: Array<{ target: unknown; failureSummary?: string }> };
const summarise = (violations: Violation[]) =>
  violations.flatMap((v) => v.nodes.map((n) => `${v.id} ${JSON.stringify(n.target)} ${n.failureSummary ?? ""}`));

const enabled = process.env.E2E_FULL_STACK === "1" && Boolean(process.env.E2E_VIDEO);
const expectTestDouble = (process.env.E2E_EXPECT_TEST_DOUBLE ?? "true") === "true";

test.describe("register, upload, process, watch, ask", () => {
  test.skip(!enabled, "set E2E_FULL_STACK=1 and E2E_VIDEO to run against a live stack");
  test.setTimeout(180_000);

  test("learner journey with accessibility checks", async ({ page }) => {
    // Deterministic speech: headless Chrome has no voices, so replace speechSynthesis with a fake
    // that "speaks" for 1.5 s and records what it was asked to say. The sync logic under test is real.
    await page.addInitScript(() => {
      const w = window as unknown as { __spoken: string[] };
      w.__spoken = [];
      const fake = {
        speaking: false, paused: false, pending: false,
        speak(u: SpeechSynthesisUtterance) {
          w.__spoken.push(u.text);
          fake.speaking = true;
          setTimeout(() => { fake.speaking = false; u.onend?.(new Event("end") as SpeechSynthesisEvent); }, 1500);
        },
        cancel() { fake.speaking = false; }, pause() {}, resume() {}, getVoices: () => [],
        addEventListener() {}, removeEventListener() {},
      };
      Object.defineProperty(window, "speechSynthesis", { value: fake, configurable: true });
    });
    const email = `learner.${Date.now()}@example.com`;
    await page.goto("/register");
    await page.getByLabel("Full name").fill("Asha Learner");
    await page.getByLabel("Email address").fill(email);
    await page.getByLabel("Password", { exact: true }).fill("Password1!");
    await page.getByRole("button", { name: "Create account" }).click();
    if (await page.getByLabel("Verification code").isVisible().catch(() => false)) {
      test.fail(true, "mock auth should not require email verification");
    }
    await page.waitForURL(/\/(dashboard|login)/, { timeout: 20_000 });
    if (page.url().includes("/login")) {
      await page.getByLabel(/email/i).fill(email);
      await page.getByLabel("Password", { exact: true }).fill("Password1!");
      await page.getByRole("button", { name: /sign in/i }).click();
      await page.waitForURL(/\/dashboard/);
    }

    const dashboardScan = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
    expect(summarise(dashboardScan.violations)).toEqual([]);

    await page.goto("/dashboard/upload");
    await page.locator('input[type="file"]').setInputFiles(path.resolve(process.env.E2E_VIDEO as string));
    await page.getByLabel("Video Title").fill("Velocity lesson (browser E2E)");
    await page.getByRole("button", { name: /upload & process video/i }).click();
    await page.getByRole("button", { name: "Open Video Workspace" }).click({ timeout: 60_000 });
    await page.waitForURL(/\/dashboard\/videos\/vid_/);

    // Processing status is announced; completion shows the provenance note.
    await expect(page.getByText(/generated automatically by/i)).toBeVisible({ timeout: 120_000 });
    await expect(page.getByText(/may contain errors/i)).toBeVisible();

    const descriptionsTab = page.getByRole("tab", { name: "Descriptions" });
    await descriptionsTab.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page.getByRole("tab", { name: "Transcript" })).toBeFocused();
    await page.keyboard.press("ArrowLeft");
    await expect(descriptionsTab).toHaveAttribute("aria-selected", "true");
    const panel = page.getByRole("tabpanel");
    if (expectTestDouble) await expect(panel.getByText(/\[TEST DOUBLE\].*time \(s\)/).first()).toBeVisible();

    // Keyboard: the play control is reachable and labelled.
    const play = page.getByRole("button", { name: /play video/i });
    await play.focus();
    await expect(play).toBeFocused();

    // Synchronisation is driven by the video clock: playing past 2 s pauses the lesson for the
    // pause_video equation description, then the lesson resumes on its own and the cue is not repeated.
    await play.click();
    const video = page.locator("video");
    const spoken = () => page.evaluate(() => (window as unknown as { __spoken: string[] }).__spoken);
    await expect.poll(async () => video.evaluate((v: HTMLVideoElement) => v.currentTime), { timeout: 15_000 })
      .toBeGreaterThan(2);
    await expect.poll(async () => video.evaluate((v: HTMLVideoElement) => v.paused), { timeout: 5_000 }).toBe(true);
    const pausedAt = await video.evaluate((v: HTMLVideoElement) => v.currentTime);
    expect(pausedAt).toBeLessThan(4);
    await expect.poll(async () => video.evaluate((v: HTMLVideoElement) => v.paused), { timeout: 20_000 }).toBe(false);
    await expect.poll(async () => video.evaluate((v: HTMLVideoElement) => v.currentTime), { timeout: 10_000 })
      .toBeGreaterThan(pausedAt + 1.5);
    expect((await spoken()).filter((t) => t.includes("v = d / t"))).toHaveLength(1);

    // Jumping to a cue's timestamp plays that cue once; earlier cues are not replayed.
    await page.getByRole("button", { name: "0:12", exact: true }).click();
    await expect.poll(async () => (await spoken()).filter((t) => t.includes("time (s)")).length, { timeout: 10_000 })
      .toBe(1);
    expect((await spoken()).filter((t) => t.includes("v = d / t"))).toHaveLength(1);
    await page.getByRole("button", { name: /pause video/i }).click();

    const workspaceScan = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag22aa"]).analyze();
    expect(summarise(workspaceScan.violations)).toEqual([]);

    await page.getByRole("tab", { name: /tutor/i }).click();
    await page.getByLabel("Ask the tutor service a question").fill("What does the graph show?");
    await page.keyboard.press("Enter");
    await expect(page.getByText(expectTestDouble ? /\[TEST DOUBLE\] The graph shows/ : /graph/i).first())
      .toBeVisible({ timeout: 30_000 });
  });
});
