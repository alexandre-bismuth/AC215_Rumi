// The account page: the weekly email, the research description, and deleting one's data. With
// sign-in optional (make app, CI), every test is the same development user, so the tests that
// change it run once (desktop), in order.
import { expect, test } from "@playwright/test";

test.describe("changes", () => {
  test.describe.configure({ mode: "serial" });
  test.beforeEach(() => test.skip(test.info().project.name !== "desktop", "changes the shared development user once"));

  async function saveDescription(page, text) {
    const research = page.getByRole("region", { name: "Your research" });
    await research.getByLabel("What you work on").fill(text);
    await research.getByRole("button", { name: "Save" }).click();
    await expect(research.getByRole("status")).toHaveText("Saved");
  }

  test("the weekly email is saved, and the email page says when it comes", async ({ page }) => {
    await page.goto("/account");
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

    await page.reload();
    await expect(on).toBeChecked();
    await expect(email.getByLabel("Day")).toHaveValue("friday");
    await expect(email.getByLabel("Time", { exact: true })).toHaveValue("18:00");
    await expect(email.getByLabel("Time zone")).toHaveValue("Asia/Tokyo");

    await email.getByRole("link", { name: "Preview the email" }).click();
    await expect(page.getByText("on Fridays at 6:00 PM (Asia/Tokyo)")).toBeVisible();
  });

  test("the research description is saved", async ({ page }) => {
    await page.goto("/account");
    const text = "I study how language models judge other models' answers.";
    await saveDescription(page, text);
    await page.reload();
    await expect(page.getByLabel("What you work on")).toHaveValue(text);
  });

  test("deleting asks first; cancelling keeps everything; confirming deletes it all", async ({ page }) => {
    await page.goto("/account");
    await saveDescription(page, "Retrieval for long documents.");

    const dialog = page.getByRole("dialog", { name: "Delete all your data?" });
    await page.getByRole("button", { name: "Delete my data" }).click();
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: "Cancel" }).click();
    await expect(dialog).toBeHidden();
    await page.reload();
    await expect(page.getByLabel("What you work on")).toHaveValue("Retrieval for long documents.");

    await page.getByRole("button", { name: "Delete my data" }).click();
    await dialog.getByRole("button", { name: "Delete my data" }).click();
    await expect(page.getByText("Your data is deleted.")).toBeVisible();

    await page.goto("/account"); // a new, empty account: the defaults
    await expect(page.getByLabel("What you work on")).toHaveValue("");
    await expect(page.getByRole("checkbox", { name: /Send me a weekly email/ })).not.toBeChecked();
  });
});

test("the account page works with the keyboard", async ({ page }) => {
  await page.goto("/account");
  const box = page.getByLabel("What you work on");
  await box.focus();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("region", { name: "Your research" }).getByRole("button", { name: "Save" })).toBeFocused();
});
