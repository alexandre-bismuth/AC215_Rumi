// The paper page and its chat. The chat's calls (GET and POST /items/<id>/chat) are answered by the
// test in the browser, so no Gemini key is needed and the answer is always the same. The paper is a
// "Must see" one, in the app in both search modes.
import { expect, test } from "@playwright/test";

const PAPER = "/items/arxiv:2501.12948";

const STATE = {
  available: true,
  access: { state: "on", credit: 10, left: 9.5 }, // Gemini is invite-only: this user has it
  level: "practitioner",
  used: 3,
  limit: 20,
  sections: [{ id: "S2", title: "2.1 Setup" }],
  paper: { messages: [], using: ["This paper, full text", "Your description"] },
  research: { messages: [], using: ["This paper, full text", "Your description", "cv-2026.pdf"] },
};

// The answer as the API streams it: one JSON event per line (src/api/chat.py).
const ANSWER = [
  { type: "start", remaining: 16 },
  { type: "delta", text: "It trains reasoning " },
  { type: "delta", text: "with **reinforcement learning** [S2]." },
  { type: "done", id: 41 },
  { type: "followups", questions: ["What reward does it use?"] },
];

// Answers the chat's calls: GET with `state`, POST with `answer` (a function of the request).
async function mockChat(page, { state = STATE, answer }) {
  const sent = [];
  await page.route("**/items/*/chat", async (route) => {
    if (route.request().method() === "GET") {
      return route.fulfill({ json: state });
    }
    sent.push(route.request().postDataJSON());
    return route.fulfill(answer());
  });
  return sent;
}

const streamed = () => ({
  contentType: "application/x-ndjson",
  body: ANSWER.map((event) => JSON.stringify(event)).join("\n") + "\n",
});

test("the paper page shows the paper, with its arXiv link and votes", async ({ page }) => {
  await mockChat(page, { answer: streamed });
  await page.goto(PAPER);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("DeepSeek-R1");
  await expect(page.getByRole("link", { name: /Open on arXiv/ })).toHaveAttribute("href", "https://arxiv.org/abs/2501.12948");
  await expect(page.getByRole("button", { name: "More like this" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Save" })).toBeVisible();
  await expect(page.getByText("Show the abstract")).toBeVisible();
  await expect(page).toHaveTitle(/DeepSeek-R1.* \| Rumi/);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, "the page scrolls sideways").toBeLessThanOrEqual(0);
});

test("a question is answered as it streams, with the paper's sections cited", async ({ page }) => {
  const sent = await mockChat(page, { answer: streamed });
  await page.goto(PAPER);
  const chat = page.getByRole("region", { name: "Ask Rumi" });
  await expect(chat.getByRole("listitem").filter({ hasText: "Your description" })).toBeVisible();

  const box = chat.getByRole("textbox", { name: "Ask a question about this paper" });
  await box.fill("How is it trained?");
  await box.press("Enter");

  const conversation = chat.getByRole("list", { name: "Conversation" });
  await expect(conversation.getByText("How is it trained?")).toBeVisible();
  await expect(conversation.getByText("It trains reasoning with reinforcement learning")).toBeVisible();
  await expect(chat.getByRole("link", { name: /Section 2\.1 Setup/ })).toHaveAttribute(
    "href",
    "https://arxiv.org/html/2501.12948#S2.SS1",
  );
  await expect(chat.getByRole("button", { name: "What reward does it use?" })).toBeVisible();
  await expect(chat.getByRole("status")).toContainText("Rumi answered");
  expect(sent).toEqual([{ mode: "paper", text: "How is it trained?", retry: false }]);
});

test("at 360 px nothing scrolls sideways, even with wide math and code in an answer", async ({ page }) => {
  const wide = {
    id: 7,
    role: "model",
    status: "done",
    text: "$$\\sum_{i=1}^{n} \\exp(f_\\phi(h_i)) \\cdot \\frac{\\partial \\mathcal{L}}{\\partial \\theta} + \\sum_{j=1}^{m} \\log p(y_j)$$\n\n`a_very_long_identifier_without_any_spaces_in_it_at_all`\n\n```\nfor step in range(number_of_training_steps): optimizer.step()\n```",
  };
  await mockChat(page, { state: { ...STATE, paper: { ...STATE.paper, messages: [wide] } }, answer: streamed });
  await page.setViewportSize({ width: 360, height: 740 });
  await page.goto(PAPER);
  await expect(page.getByRole("list", { name: "Conversation" })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, "the page scrolls sideways").toBeLessThanOrEqual(0);
});

test("the two modes are tabs, usable with the keyboard", async ({ page }) => {
  await mockChat(page, { answer: streamed });
  await page.goto(PAPER);
  const about = page.getByRole("tab", { name: "About this paper" });
  await expect(about).toHaveAttribute("aria-selected", "true");
  await about.focus();
  await page.keyboard.press("ArrowRight");
  const research = page.getByRole("tab", { name: "For my research" });
  await expect(research).toBeFocused();
  await expect(research).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("listitem").filter({ hasText: "cv-2026.pdf" })).toBeVisible();
});

test("the daily limit is explained, and the question is kept", async ({ page }) => {
  await mockChat(page, { answer: () => ({ status: 429, json: { detail: "Daily limit reached" } }) });
  await page.goto(PAPER);
  const box = page.getByRole("textbox", { name: "Ask a question about this paper" });
  await box.fill("One more question");
  await box.press("Enter");
  await expect(page.getByText("You've asked 20 questions in the last 24 hours")).toBeVisible();
  await expect(box).toBeDisabled();
  await expect(box).toHaveValue("One more question");
});

test("without a Gemini key the chat says it isn't available", async ({ page }) => {
  await mockChat(page, { state: { ...STATE, available: false }, answer: streamed });
  await page.goto(PAPER);
  await expect(page.getByText("The chat isn't available here")).toBeVisible();
});
