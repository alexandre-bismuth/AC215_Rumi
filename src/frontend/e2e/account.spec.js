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

test("the account page works with the keyboard", async ({ page }) => {
  await page.goto("/account", { waitUntil: "networkidle" }); // React has taken over the page
  const box = page.getByLabel("What you work on");
  await box.focus();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("region", { name: "Your research" }).getByRole("button", { name: "Save" })).toBeFocused();
});
