// The account page, read only: its parts and the keyboard. What changes the account is in
// account.last.js, which runs after every other test.
import { expect, test } from "@playwright/test";

test("the account page shows each part", async ({ page }) => {
  await page.goto("/account");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Account");
  for (const part of ["Your research", "Weekly email", "Delete my data"]) {
    await expect(page.getByRole("region", { name: part })).toBeVisible();
  }
});

test("the weekly email can be set with the keyboard", async ({ page }) => {
  await page.goto("/account", { waitUntil: "networkidle" }); // React has taken over the page
  const on = page.getByRole("checkbox", { name: /Send me a weekly email/ });
  await on.focus();
  if (await on.isChecked()) await page.keyboard.press("Space"); // start from off
  await expect(page.getByLabel("Day")).toBeDisabled();
  await page.keyboard.press("Space");
  await expect(on).toBeChecked();
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Day")).toBeFocused(); // no day or time while off; both once on
});
