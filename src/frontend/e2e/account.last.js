// The account page's changes: the weekly email, the research description, and deleting one's data.
// With sign-in optional (make app, CI), every browser test is the same development user, so these
// run last, once, after every other test (the "last" project in playwright.config.js).
import { expect, test } from "@playwright/test";

test.describe("changes", () => {
  test.describe.configure({ mode: "serial" });

  async function saveDescription(page, text) {
    const research = page.getByRole("region", { name: "Your research" });
    await research.getByLabel("What you work on").fill(text);
    await research.getByRole("button", { name: "Save" }).click();
    await expect(research.getByRole("status")).toHaveText("Saved");
  }

  test("the weekly email is saved, and the email page says when it comes", async ({ page }) => {
    await page.goto("/account", { waitUntil: "networkidle" }); // React has taken over the forms
    const email = page.getByRole("region", { name: "Weekly email" });
    const on = email.getByRole("checkbox", { name: /Send me a weekly email/ });
    await on.uncheck();
    await expect(email.getByLabel("Day")).toBeDisabled(); // no day or time while it is off
    await on.check();
    await email.getByLabel("Day").selectOption("friday");
    await email.getByLabel("Time", { exact: true }).selectOption("18:00");
    await email.getByLabel("Time zone").selectOption("Asia/Tokyo");
    await email.getByRole("button", { name: "Save" }).click();
    await expect(email.getByRole("status")).toHaveText("Saved");

    await page.reload({ waitUntil: "networkidle" });
    await expect(on).toBeChecked();
    await expect(email.getByLabel("Day")).toHaveValue("friday");
    await expect(email.getByLabel("Time", { exact: true })).toHaveValue("18:00");
    await expect(email.getByLabel("Time zone")).toHaveValue("Asia/Tokyo");

    await email.getByRole("link", { name: "Preview the email" }).click();
    await expect(page.getByText("on Fridays at 6:00 PM (Asia/Tokyo)")).toBeVisible();
  });

  test("the research description is saved", async ({ page }) => {
    await page.goto("/account", { waitUntil: "networkidle" }); // React has taken over the forms
    const text = "I study how language models judge other models' answers.";
    await saveDescription(page, text);
    await page.reload({ waitUntil: "networkidle" });
    await expect(page.getByLabel("What you work on")).toHaveValue(text);
  });

  test("deleting asks first; cancelling keeps everything; confirming deletes it all", async ({ page }) => {
    await page.goto("/account", { waitUntil: "networkidle" }); // React has taken over the forms
    await saveDescription(page, "Retrieval for long documents.");

    const dialog = page.getByRole("dialog", { name: "Delete all your data?" });
    await page.getByRole("button", { name: "Delete my data" }).click();
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect(dialog).toBeHidden();
    await page.reload({ waitUntil: "networkidle" });
    await expect(page.getByLabel("What you work on")).toHaveValue("Retrieval for long documents.");

    await page.getByRole("button", { name: "Delete my data" }).click();
    await dialog.getByRole("button", { name: "Delete my data" }).click();
    await expect(page).toHaveURL(/\/account\/deleted$/);
    await expect(page.getByRole("heading", { name: "Your data is deleted" })).toBeVisible();

    await page.goto("/account"); // a new, empty account: the defaults
    await expect(page.getByLabel("What you work on")).toHaveValue("");
    await expect(page.getByRole("checkbox", { name: /Send me a weekly email/ })).not.toBeChecked();
  });
});
