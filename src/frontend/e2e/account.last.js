// The account page's changes: the email on Mondays and Fridays, and deleting one's data.
// With sign-in optional (make app, CI), every browser test is the same development user, so these
// run last, once, after every other test (the "last" project in playwright.config.js).
import { expect, test } from "@playwright/test";

// This device's time zone, unlike any saved one: the page offers to use it once React runs in the
// browser, which tells the test the form is ready ("networkidle" never comes in production, where
// links to pages other lanes haven't merged yet stay pending as prefetches).
test.use({ timezoneId: "Pacific/Auckland" });

async function openAccount(page, reload = false) {
  await (reload ? page.reload() : page.goto("/account"));
  await expect(page.getByRole("button", { name: /Use this device’s time zone/ })).toBeVisible();
}

test.describe("changes", () => {
  test.describe.configure({ mode: "serial" });

  test("the email is saved, and the email page says when it comes", async ({ page }) => {
    await openAccount(page);
    const email = page.getByRole("region", { name: "Twice-weekly email" });
    const on = email.getByRole("checkbox", { name: /Email me my best papers/ });
    await on.uncheck();
    await expect(email.getByLabel("Time", { exact: true })).toBeDisabled(); // no time while it is off
    await on.check();
    await email.getByLabel("Time", { exact: true }).selectOption("18:00");
    await email.getByLabel("Time zone").selectOption("Asia/Tokyo");
    await email.getByRole("button", { name: "Save" }).click();
    await expect(email.getByRole("status")).toHaveText("Saved");

    await openAccount(page, true);
    await expect(on).toBeChecked();
    await expect(email.getByLabel("Time", { exact: true })).toHaveValue("18:00");
    await expect(email.getByLabel("Time zone")).toHaveValue("Asia/Tokyo");

    await email.getByRole("link", { name: "Preview the email" }).click();
    await expect(page.getByText("on Mondays and Fridays at 6:00 PM (Asia/Tokyo)")).toBeVisible();
  });

  test("deleting asks first; cancelling keeps everything; confirming deletes it all", async ({ page }) => {
    await openAccount(page);
    const email = page.getByRole("region", { name: "Twice-weekly email" });
    await email.getByRole("checkbox", { name: /Email me my best papers/ }).check();
    await email.getByRole("button", { name: "Save" }).click();
    await expect(email.getByRole("status")).toHaveText("Saved");

    const dialog = page.getByRole("dialog", { name: "Delete all your data?" });
    await page.getByRole("button", { name: "Delete my data" }).click();
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect(dialog).toBeHidden();
    await openAccount(page, true);
    await expect(page.getByRole("checkbox", { name: /Email me my best papers/ })).toBeChecked();

    await page.getByRole("button", { name: "Delete my data" }).click();
    await dialog.getByRole("button", { name: "Delete my data" }).click();
    await expect(page).toHaveURL(/\/account\/deleted$/);
    await expect(page.getByRole("heading", { name: "Your data is deleted" })).toBeVisible();

    await page.goto("/account"); // a new, empty account: the defaults
    await expect(page.getByRole("checkbox", { name: /Email me my best papers/ })).not.toBeChecked();
  });
});
