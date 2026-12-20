import { expect, test } from "@playwright/test";

test("a learner can open a YouTube lesson with the keyboard", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("drishtiai-auth-session", JSON.stringify({
    version: 0, state: { accessToken: "fixture", user: { role: "learner", name: "Tester" } },
  })));
  let release!: () => void;
  const processing = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/lessons**", async route => {
    const req = route.request();
    const url = new URL(req.url());
    if (url.pathname.startsWith("/dashboard/")) return route.continue();
    if (url.pathname === "/lessons" && req.method() === "GET") return route.fulfill({json: [{id:"example",title:"Algebra",status:"ready"}]});
    if (url.pathname === "/lessons") {
      expect(req.postData()).toContain("https://youtu.be/OU3XJsNX6HI");
      expect(req.headers().authorization).toBe("Bearer fixture");
      await processing;
      return route.fulfill({json: {id: "example", status:"ready"}});
    }
    return route.fulfill({json:{
      lesson_id:"example", mode:"live", status:"ready", notice:"Estimated timestamps",
    }});
  });
  await page.goto("/dashboard/upload");
  await page.getByRole("link",{name:/PDF & YouTube Lessons/}).click();
  await page.getByPlaceholder("https://youtu.be/…").fill("https://youtu.be/OU3XJsNX6HI");
  await page.getByRole("button",{name:"Submit lesson"}).press("Enter");
  await expect(page.getByRole("status").filter({hasText:"Processing your lesson"})).toBeVisible();
  release();
  await expect(page.getByText(/Lesson ready/)).toBeVisible();
  await expect(page.getByText(/AI-generated lesson/)).toBeVisible();
  await page.getByRole("button",{name:/Open lesson/}).press("Enter");
  await expect(page.getByText("Estimated timestamps")).toBeVisible();
});
