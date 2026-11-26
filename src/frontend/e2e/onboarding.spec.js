// Onboarding, topics and sources (lane A) at desktop and phone width: each page fits the screen and
// names its controls. The flows that save things are in onboarding.last.js, which runs after every
// other test: they change the shared development user.
import { expect, test } from "@playwright/test";

test("onboarding, topics and sources fit the screen, with named controls", async ({ page }) => {
  for (const path of ["/welcome", "/welcome/topics", "/topics", "/account/sources", "/account/topics"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `${path} scrolls sideways`).toBeLessThanOrEqual(0);
  }
  await page.goto("/welcome");
  await expect(page.getByRole("button", { name: "Choose files" })).toBeVisible();
  await expect(page.getByText("Soon")).toHaveCount(2); // Notion and Slack: shown, with nothing to click
});
