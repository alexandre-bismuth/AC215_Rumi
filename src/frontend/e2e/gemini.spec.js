// Invite-only Gemini (components/gemini): the request block on /welcome, /account and a paper's
// page, and the admin page. make app counts its user as approved and makes them an admin
// (src/api/invites.py, docker-compose.yml), so the real pages show "on" there; the other states
// are shown by answering the chat's GET in the browser, as paper-chat.spec.js does. The request
// and approval themselves are tested in the API (tests/integration/test_invites.py).
import { expect, test } from "@playwright/test";

const PAPER = "/items/arxiv:2501.12948"; // a "Must see" paper, in both search modes
const STATE = {
  available: true,
  level: "practitioner",
  used: 0,
  limit: 20,
  sections: [],
  paper: { messages: [], using: ["This paper, abstract only"] },
  research: { messages: [], using: ["This paper, abstract only"] },
};

// The chat's GET answered with this access; a question answered with `answer`.
async function mockChat(page, access, answer = () => ({ status: 500, json: {} })) {
  await page.route("**/items/*/chat", (route) =>
    route.request().method() === "GET" ? route.fulfill({ json: { ...STATE, access } }) : route.fulfill(answer()),
  );
}

const chat = (page) => page.getByRole("region", { name: "Ask Rumi" });

test("without Gemini, the paper page offers it where the chat would be", async ({ page }) => {
  await mockChat(page, { state: "none" });
  await page.goto(PAPER);
  await expect(chat(page).getByText("The chat is one of Rumi’s Gemini features")).toBeVisible();
  await expect(chat(page).getByRole("button", { name: "Enable Gemini features" })).toBeVisible();
  await expect(chat(page).getByRole("textbox")).toHaveCount(0);
});

for (const [state, says] of [
  ["requested", "You asked for the Gemini features"],
  ["declined", "wasn’t approved"],
  ["used_up", "You’ve used your $10.00 of Gemini credit"],
]) {
  test(`a user whose request is ${state} sees it instead of the chat`, async ({ page }) => {
    await mockChat(page, { state, credit: 10, left: 0 });
    await page.goto(PAPER);
    await expect(chat(page).getByText(says)).toBeVisible();
    await expect(chat(page).getByRole("button", { name: "Enable Gemini features" })).toHaveCount(0);
    await expect(chat(page).getByRole("textbox")).toHaveCount(0);
  });
}

test("when the credit runs out mid-chat, the chat says so and stops", async ({ page }) => {
  await mockChat(page, { state: "on", credit: 10, left: 0.01 }, () => ({ status: 403, json: { detail: { state: "used_up" } } }));
  await page.goto(PAPER);
  const box = chat(page).getByRole("textbox", { name: "Ask a question about this paper" });
  await box.fill("One more question");
  await box.press("Enter");
  await expect(chat(page).getByText("You’ve used your $10.00 of Gemini credit")).toBeVisible();
  await expect(box).toBeDisabled();
  await expect(box).toHaveValue("One more question"); // kept, as for the daily limit
});

test("saved conversations stay readable once Gemini is off, and can be cleared", async ({ page }) => {
  const saved = [
    { id: 1, role: "user", text: "What is new here?", status: "done" },
    { id: 2, role: "model", text: "It trains reasoning with RL.", status: "done" },
  ];
  await page.route("**/items/*/chat", (route) =>
    route.fulfill({ json: { ...STATE, paper: { ...STATE.paper, messages: saved }, access: { state: "used_up", credit: 10, left: 0 } } }),
  );
  await page.goto(PAPER);
  const conversation = chat(page).getByRole("list", { name: "Conversation" });
  await expect(conversation.getByText("It trains reasoning with RL.")).toBeVisible();
  await expect(chat(page).getByText("You’ve used your $10.00 of Gemini credit")).toBeVisible();
  await expect(chat(page).getByRole("textbox", { name: "Ask a question about this paper" })).toBeDisabled();
  await expect(chat(page).getByRole("button", { name: "Retry" })).toHaveCount(0);
  await expect(chat(page).getByRole("button", { name: "Start over" })).toBeVisible();
});

test("a refusal for another reason shows that reason", async ({ page }) => {
  await mockChat(page, { state: "on", credit: 10, left: 5 }, () => ({ status: 403, json: { detail: { state: "declined" } } }));
  await page.goto(PAPER);
  const box = chat(page).getByRole("textbox", { name: "Ask a question about this paper" });
  await box.fill("A question");
  await box.press("Enter");
  await expect(chat(page).getByText("wasn’t approved")).toBeVisible();
  await expect(box).toBeDisabled();
});

test("a refusal from elsewhere isn't taken for Gemini being off", async ({ page }) => {
  await mockChat(page, { state: "on", credit: 10, left: 5 }, () => ({ status: 403, json: { detail: "Not from this site" } }));
  await page.goto(PAPER);
  const box = chat(page).getByRole("textbox", { name: "Ask a question about this paper" });
  await box.fill("A question");
  await box.press("Enter");
  await expect(chat(page).getByText("The chat is off for your account.")).toBeVisible();
  await expect(box).toBeEnabled();
});

test("the welcome page shows the Gemini card above the sources", async ({ page }) => {
  await page.goto("/welcome");
  const card = page.getByRole("region", { name: "Gemini features" });
  await expect(card.getByText("Invite only")).toBeVisible();
  // make app's user is approved; without a Gemini key (CI), the card says there is none.
  await expect(card.getByRole("status")).toContainText(/Gemini features are on|used your|no Gemini key/);
});

test("the account page shows the Gemini state, and an admin the requests", async ({ page }) => {
  await page.goto("/account");
  const part = page.getByRole("region", { name: "Gemini features" });
  await expect(part.getByRole("status")).toContainText(/Gemini features are (on|off)|used your/); // off: no key (CI)
  await part.getByRole("link", { name: /Gemini requests: \d+ waiting/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Gemini requests" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Waiting \(\d+\)/ })).toBeVisible();
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, "the page scrolls sideways").toBeLessThanOrEqual(0);
});
