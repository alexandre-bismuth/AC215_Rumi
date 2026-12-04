// The account page, read only: its parts and the keyboard. What changes the account is in
// account.last.js, which runs after every other test.
import { expect, test } from "@playwright/test";

// This device's time zone, unlike any saved one: the page offers to use it once React runs in the
// browser, which tells the test the form is ready ("networkidle" never comes in production, where
// links to pages other lanes haven't merged yet stay pending as prefetches).
test.use({ timezoneId: "Pacific/Auckland" });

async function openAccount(page, reload = false) {
  await (reload ? page.reload() : page.goto("/account"));
  await expect(page.getByRole("button", { name: /Use this device’s time zone/ })).toBeVisible();
}

test("the account page shows each part", async ({ page }) => {
  await page.goto("/account");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Account");
  for (const part of ["Your research", "Twice-weekly email", "Delete my data"]) {
    await expect(page.getByRole("region", { name: part })).toBeVisible();
  }
});

test("the email can be set with the keyboard", async ({ page }) => {
  await openAccount(page);
  const on = page.getByRole("checkbox", { name: /Email me my best papers/ });
  await on.focus();
  if (await on.isChecked()) await page.keyboard.press("Space"); // start from off
  const time = page.getByLabel("Time", { exact: true });
  await expect(time).toBeDisabled();
  await page.keyboard.press("Space");
  await expect(on).toBeChecked();
  await page.keyboard.press("Tab");
  await expect(time).toBeFocused(); // reachable once the email is on
});
