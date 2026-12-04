// Onboarding, topics and sources (lane A): step 1's sources, step 2's topics, /topics and the
// account's sources page. They save the shared development user's sources and topics, so they run
// in the "last" project, after every other test and one file at a time (playwright.config.js).
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { expect, test } from "@playwright/test";

// A one-page PDF showing `text`, written by hand as in the API's tests (test_connectors.py).
function pdf(text) {
  const stream = `BT /F1 12 Tf 72 720 Td (${text}) Tj ET`;
  const objects = [
    "<< /Type /Catalog /Pages 2 0 R >>",
    "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
    `<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`,
    "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
  ];
  let out = "%PDF-1.4\n";
  const offsets = objects.map((body, i) => {
    const offset = out.length;
    out += `${i + 1} 0 obj\n${body}\nendobj\n`;
    return offset;
  });
  const xref = out.length;
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n`;
  out += offsets.map((o) => `${String(o).padStart(10, "0")} 00000 n \n`).join("");
  out += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return Buffer.from(out, "latin1");
}

// Wait until React has taken over the page (hydration): a click or a file before then is lost.
// React marks each element it manages with a "__reactProps$…" key. (Waiting for the network to go
// quiet doesn't work: the production build keeps prefetching.)
async function hydrated(page) {
  await page.waitForFunction(() => {
    const button = document.querySelector("main button");
    return button && Object.keys(button).some((key) => key.startsWith("__reactProps$"));
  });
}

async function open(page, path) {
  await page.goto(path);
  await hydrated(page);
}

async function upload(page, name, mimeType, buffer) {
  // The drop zone's file input (the only one that takes several files); "Choose files" opens it.
  await page.locator('input[type="file"][multiple]').setInputFiles({ name, mimeType, buffer });
  return page.getByRole("list", { name: "Your documents" }).getByRole("listitem").filter({ hasText: name });
}

async function uploadPdf(page, name, text) {
  return upload(page, name, "application/pdf", pdf(text));
}

test.describe("onboarding flows", () => {
  test.describe.configure({ mode: "serial" });

  test("a PDF and a few words, then topics, then the front page", async ({ page }) => {
    await open(page, "/welcome");
    await expect(page.getByRole("heading", { name: "Show Rumi what you work on" })).toBeVisible();
    const name = `cv-${Date.now()}.pdf`;
    const row = await uploadPdf(page, name, "Dense retrieval for recommender systems");
    await expect(row).toContainText("1 page");
    await page.getByLabel("In your own words").fill("I work on dense retrieval to recommend papers.");
    await page.getByRole("button", { name: "Continue" }).click();

    await expect(page).toHaveURL(/\/welcome\/topics$/);
    await expect(page.getByRole("heading", { name: "Pick what to follow" })).toBeVisible();
    // Without Gemini (CI), the suggestions are the catalog's names found in what was shared.
    const fromWork = page.getByRole("region", { name: "From your work" });
    await expect(fromWork.getByRole("button", { name: "Retrieval and embeddings" })).toBeVisible();
    await expect(page.getByRole("region", { name: "Hottest" })).toBeVisible();

    // The search, from the keyboard: type, then Enter picks the first match (or, if it was
    // picked already, as when this test runs twice on a laptop, unpicks it).
    const search = page.getByRole("combobox", { name: "Anything else" });
    await search.fill("symplectic");
    const option = page.getByRole("option").first();
    await expect(option).toContainText("Symplectic geometry");
    const wasPicked = (await option.textContent()).endsWith("Added");
    await search.press("Enter");
    await expect(page.getByRole("listbox")).toBeHidden(); // closed after a pick
    const chip = page.getByRole("button", { name: /^Symplectic geometry/ });
    await expect(chip).toHaveAttribute("aria-pressed", wasPicked ? "false" : "true");

    await page.getByLabel("Email me my top papers on Mondays and Fridays").check();
    await page.getByRole("button", { name: "Build my front page" }).click();
    await expect(page).toHaveURL(/\/$/, { timeout: 30_000 }); // the front page can take a while to build
  });

  test("a link to a private address is refused, with the reason", async ({ page }) => {
    await open(page, "/welcome");
    const field = page.getByLabel("Any other page");
    await field.fill("http://127.0.0.1/admin");
    await field.press("Enter");
    // The reason is tied to the field, so screen readers read it with it.
    await expect(field).toHaveAccessibleDescription("Rumi only opens public web pages.");
    await expect(field).toHaveAttribute("aria-invalid", "true");
  });

  test("on /topics, a followed topic stays followed after a reload, then can be unfollowed", async ({ page }) => {
    await open(page, "/topics");
    const yours = page.getByRole("region", { name: "Your topics" });
    const topic = page.getByRole("region", { name: "Research areas" }).getByRole("button", { name: "Causal inference" });
    // The chip changes at once; the save (a server action, POSTed to this page) answers after.
    const saved = () => page.waitForResponse((r) => r.request().method() === "POST" && r.url().endsWith("/topics"));
    await Promise.all([saved(), topic.click()]);
    await expect(topic).toHaveAttribute("aria-pressed", "true");
    await page.reload();
    await hydrated(page);
    await expect(yours.getByRole("button", { name: "Causal inference" })).toBeVisible();
    await Promise.all([saved(), yours.getByRole("button", { name: "Causal inference" }).click()]);
    await page.reload();
    await hydrated(page);
    await expect(yours.getByRole("button", { name: "Causal inference" })).toHaveCount(0);
  });

  test("an Obsidian folder is read in the browser: its notes, not its settings", async ({ page }) => {
    const vault = fs.mkdtempSync(path.join(os.tmpdir(), "vault-"));
    fs.writeFileSync(path.join(vault, "Retrieval ideas.md"), "Try late interaction for RAG.");
    fs.mkdirSync(path.join(vault, ".obsidian"));
    fs.writeFileSync(path.join(vault, ".obsidian", "workspace.md"), "settings, not notes");
    fs.writeFileSync(path.join(vault, "diagram.png"), "not text");
    await open(page, "/account/sources");
    const added = page.getByRole("list", { name: "Your Obsidian" });
    if (await added.count()) {
      await added.getByRole("button", { name: /^Remove/ }).click(); // left by an earlier run
      await added.getByRole("button", { name: "Remove", exact: true }).click();
    }
    await page.locator("input[webkitdirectory]").setInputFiles(vault); // "Choose a folder" opens it
    await expect(added.getByRole("listitem")).toContainText(path.basename(vault));
    await expect(added.getByRole("listitem")).toContainText("1 note");
  });

  test("Markdown and other documents are read too; others say what Rumi reads", async ({ page }) => {
    await open(page, "/account/sources");
    const name = `ideas-${Date.now()}.md`;
    const row = await upload(page, name, "text/markdown", Buffer.from("# Ideas\nLate interaction for retrieval"));
    await expect(row).toContainText("6 words");
    await row.getByRole("button", { name: `Remove ${name}` }).click();
    await row.getByRole("button", { name: "Remove", exact: true }).click();
    await expect(row).toHaveCount(0);

    const photo = await upload(page, "photo.png", "image/png", Buffer.from("not a document"));
    await expect(photo).toContainText("Rumi reads PDF, Word");
    await photo.getByRole("button", { name: "Dismiss" }).click();
    await expect(photo).toHaveCount(0);
  });

  test("on the account page, a source is removed once confirmed", async ({ page }) => {
    await open(page, "/account/sources");
    await expect(page.getByRole("heading", { name: "Your sources" })).toBeVisible();
    const name = `paper-${Date.now()}.pdf`;
    const row = await uploadPdf(page, name, "Machine translation");
    await expect(row).toContainText("1 page");
    await row.getByRole("button", { name: `Remove ${name}` }).click();
    await expect(row.getByRole("button", { name: "Remove", exact: true })).toBeFocused();
    await row.getByRole("button", { name: "Remove", exact: true }).click();
    await expect(row).toHaveCount(0);
    await page.reload();
    await hydrated(page);
    await expect(page.getByText(name)).toHaveCount(0);
  });
});
