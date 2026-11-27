// The frame every page shares: top bar, footer, keyboard access, phone width, the 404 page.
import { expect, test } from "@playwright/test";

test("the top bar and footer frame the page, and the API answers", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("link", { name: "Rumi", exact: true })).toBeVisible();
  await expect(page.getByRole("contentinfo").getByText("All systems working")).toBeVisible();
  await expect(page.getByRole("link", { name: "Privacy" })).toBeVisible();
});

test("the first Tab offers to skip to the content", async ({ page }) => {
  await page.goto("/");
  await page.keyboard.press("Tab");
  const skip = page.getByRole("link", { name: "Skip to content" });
  await expect(skip).toBeFocused();
  await skip.press("Enter");
  await expect(page).toHaveURL(/#main$/);
});

test("no page scrolls sideways", async ({ page }) => {
  for (const path of ["/", "/welcome", "/no-such-page"]) {
    await page.goto(path);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `${path} scrolls sideways`).toBeLessThanOrEqual(0);
  }
});

test("an unknown page answers 404 and says so", async ({ page }) => {
  const response = await page.goto("/no-such-page");
  expect(response.status()).toBe(404);
  await expect(page.getByText("Page not found")).toBeVisible();
});
