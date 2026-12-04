// The weekly email's unsubscribe link, with no sign-in: the page and its button, and the one-click
// address mail clients post to. A made-up token: the API answers an unknown one as a known one, so
// the page shows the same thing (the API's tests check that the right reader is turned off).
import { expect, test } from "@playwright/test";

test("the link's page unsubscribes with one button, and fits the screen", async ({ page }) => {
  await page.goto("/unsubscribe?token=made-up-token");
  await expect(page).toHaveTitle("Unsubscribe | Rumi");
  await expect(page.getByRole("heading", { name: "Unsubscribe from the twice-weekly email" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await page.getByRole("button", { name: "Unsubscribe" }).click();
  await expect(page.getByRole("heading", { name: "You’re unsubscribed" })).toBeVisible();
  await expect(page).toHaveURL(/\/unsubscribe\?done=1$/); // the token is gone from the address
  await expect(page.getByRole("link", { name: "Your account" })).toHaveAttribute("href", "/account#email");
});

test("a link without its token says to use the account page", async ({ page }) => {
  await page.goto("/unsubscribe");
  await expect(page.getByText("This link is incomplete.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Unsubscribe" })).toHaveCount(0);
});

test("a mail client's one-click post gets an empty 200; a browser gets the page", async ({ request, page }) => {
  const posted = await request.post("/unsubscribe/one-click?token=made-up-token", { form: { "List-Unsubscribe": "One-Click" } });
  expect(posted.status()).toBe(200);
  expect(await posted.text()).toBe("");
  await page.goto("/unsubscribe/one-click?token=made-up-token");
  await expect(page).toHaveURL(/\/unsubscribe\?token=made-up-token$/);
});
