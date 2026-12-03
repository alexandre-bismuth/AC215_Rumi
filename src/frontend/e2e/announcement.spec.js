// An item that isn't an arXiv paper: mock mode's example announcement (src/api/mock_items.json).
// Its page names its source and kind, links to its own page, and can be saved, voted on and asked
// about. The chat's calls are answered by the test, as in paper-chat.spec.js. Skipped where the
// example doesn't exist (live mode).
import { expect, test } from "@playwright/test";

const NEWS = "/items/openai:new-embedding-models-and-api-updates";
const PAGE = "https://openai.com/index/new-embedding-models-and-api-updates/";

async function open(page) {
  const response = await page.goto(NEWS);
  test.skip(response.status() === 404, "the example announcement is mock mode's");
}

// Both conversations empty, Gemini on, and an answer citing the announcement's one section.
async function mockChat(page) {
  const using = ["This announcement, excerpt only", "Your description"];
  await page.route("**/items/*/chat", (route) =>
    route.request().method() === "GET"
      ? route.fulfill({ json: {
          available: true, access: { state: "on", credit: 10, left: 9.5 }, level: "practitioner",
          used: 0, limit: 20, sections: [{ id: "S1", title: "Pricing" }],
          paper: { messages: [], using }, research: { messages: [], using },
        } })
      : route.fulfill({ contentType: "application/x-ndjson", body: [
          { type: "start", remaining: 19 }, { type: "delta", text: "Prices are lower [S1]." }, { type: "done", id: 1 },
        ].map((event) => JSON.stringify(event)).join("\n") + "\n" }),
  );
}

test("an announcement's page names its source, links to its page and never says arXiv", async ({ page }) => {
  await mockChat(page);
  await open(page);
  const article = page.locator("article");
  await expect(article.getByText("OpenAI announcement, published 25 January 2024")).toBeVisible();
  await expect(page.getByRole("link", { name: /Open on OpenAI/ })).toHaveAttribute("href", PAGE);
  await expect(article.getByText("Show the excerpt")).toBeVisible();
  await expect(article).not.toContainText("arXiv");
  await expect(page).toHaveTitle(/New embedding models and API updates \| Rumi/);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, "the page scrolls sideways").toBeLessThanOrEqual(0);
});

test("an announcement can be asked about, its citations opening its page", async ({ page }) => {
  await mockChat(page);
  await open(page);
  const chat = page.getByRole("region", { name: "Ask Rumi" });
  await expect(chat.getByRole("tab", { name: "About this announcement" })).toHaveAttribute("aria-selected", "true");
  const box = chat.getByRole("textbox", { name: "Ask a question about this announcement" });
  await box.fill("What changed?");
  await box.press("Enter");
  await expect(chat.getByRole("list", { name: "Conversation" }).getByText("Prices are lower")).toBeVisible();
  await expect(chat.getByRole("link", { name: "Section Pricing, on OpenAI (opens in a new tab)" })).toHaveAttribute("href", PAGE);
  await expect(chat).not.toContainText("arXiv");
});

test("an announcement can be saved and voted on", async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "changes the shared development user");
  await open(page);
  const article = page.locator("article");
  for (const name of [/^Save/, "More like this"]) {
    const button = article.getByRole("button", { name });
    const before = await button.getAttribute("aria-pressed");
    await button.click();
    await expect(button).toHaveAttribute("aria-pressed", before === "true" ? "false" : "true");
    await expect(button).toHaveAttribute("aria-busy", "false"); // the API has answered
    await page.reload();
    await expect(article.getByRole("button", { name })).toHaveAttribute("aria-pressed", before === "true" ? "false" : "true");
    await article.getByRole("button", { name }).click(); // back as it was
    await expect(article.getByRole("button", { name })).toHaveAttribute("aria-pressed", before);
    await expect(article.getByRole("button", { name })).toHaveAttribute("aria-busy", "false");
  }
});
