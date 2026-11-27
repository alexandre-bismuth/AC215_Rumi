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
  await expect(page.getByRole("heading", { name: "Semantic Scholar" })).toBeVisible();
  await expect(page.getByLabel("Your name or author page")).toBeVisible();
  await expect(page.getByRole("heading", { name: "LinkedIn" })).toHaveCount(0);
  await expect(page.getByText("Soon")).toHaveCount(0);
});

// make app and CI have no GitHub, Notion or Slack app set up (no client id or secret): those
// accounts aren't offered at all, and their start links send the browser back.
test("accounts whose app isn't set up aren't offered", async ({ page }) => {
  await page.goto("/welcome");
  await expect(page.getByRole("heading", { name: "Obsidian" })).toBeVisible();
  for (const name of ["GitHub", "Notion", "Slack"]) {
    await expect(page.getByRole("heading", { name, exact: true })).toHaveCount(0);
  }
  await expect(page.getByRole("link", { name: "Connect" })).toHaveCount(0);
  await page.goto("/connect/notion?from=welcome");
  await expect(page).toHaveURL(/\/welcome$/);
});
