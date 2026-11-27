// The home (components/home): the front page, its filters, Save, More like this, Saved and search,
// in a real browser on the running app. They work on mock or live papers alike: they read what the
// API returns rather than expecting given papers.
import { expect, test } from "@playwright/test";

const API = process.env.E2E_API_URL ?? "http://localhost:9000";
// Broad enough that the example day (make app) has several papers close to it.
const PROFILE =
  "I build LLM agents trained with reinforcement learning, and study retrieval-augmented " +
  "generation, speech recognition for low-resource languages, and how to evaluate language models.";

// make app has no sign-in: every page acts for the development user, whose profile this sets.
test.beforeEach(async ({ request }) => {
  const saved = await request.post(`${API}/profile`, { data: { interests: PROFILE } });
  expect(saved.ok()).toBeTruthy();
});

// Tests that change the development user's saved papers or votes run in one browser only, so
// the desktop and phone runs don't change them under each other.
function onlyOnDesktop(testInfo) {
  test.skip(testInfo.project.name !== "desktop", "changes the shared development user");
}

const lead = (page) => page.locator("article").first();

test("the front page leads with a top pick and says why", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1, name: "For you" })).toBeVisible();
  await expect(lead(page).getByText("Top pick for you.")).toBeVisible();
  await expect(lead(page).getByText(/^(You follow |Close to your research description)/)).toBeVisible();
  const ask = lead(page).getByRole("link", { name: "Ask about this paper" });
  await expect(ask).toHaveAttribute("href", /^\/items\/arxiv:/);
  await expect(page.getByRole("heading", { name: "Your topics today" })).toBeVisible();
});

test("the top pick's paper page says why in the same box, without a heading", async ({ page }) => {
  await page.goto("/");
  const why = lead(page).getByText(/^(You follow |Close to your research description)/);
  const reason = await why.textContent();
  await lead(page).getByRole("link", { name: "Ask about this paper" }).click();
  await expect(page).toHaveURL(/\/items\/arxiv:/);
  await expect(page.getByRole("main").getByText(reason, { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Why it's here" })).toHaveCount(0);
});

test("a source filter is a link that marks itself as chosen", async ({ page }) => {
  await page.goto("/");
  const arxiv = page.getByRole("navigation", { name: "Sources" }).getByRole("link", { name: "arXiv" });
  await arxiv.click();
  await expect(page).toHaveURL(/\/\?source=arxiv$/);
  await expect(arxiv).toHaveAttribute("aria-current", "true");
  await expect(lead(page)).toBeVisible();
});

test("a saved paper is on Saved until it is removed", async ({ page }, testInfo) => {
  onlyOnDesktop(testInfo);
  await page.goto("/");
  const headline = await lead(page).locator("h2").innerText();
  const save = lead(page).getByRole("button", { name: /^Save/ });
  if ((await save.getAttribute("aria-pressed")) === "true") {
    await save.click(); // saved by an earlier run: start from unsaved
    await expect(save).toHaveAttribute("aria-pressed", "false");
    await expect(save).toHaveAttribute("aria-busy", "false");
  }
  await save.click();
  await expect(save).toHaveAttribute("aria-pressed", "true");
  await expect(save).toHaveAttribute("aria-busy", "false"); // the API has answered

  await page.getByRole("navigation", { name: "Main" }).first().getByRole("link", { name: "Saved" }).click();
  await expect(page).toHaveURL(/\/saved$/);
  const card = page.locator("article", { has: page.getByRole("heading", { name: headline }) });
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Save" }).click();
  await expect(card.getByRole("button", { name: "Save" })).toHaveAttribute("aria-busy", "false");
  await page.reload();
  await expect(page.getByRole("heading", { name: headline })).toHaveCount(0);
});

test("More like this and Less like this keep the last choice after a reload", async ({ page }, testInfo) => {
  onlyOnDesktop(testInfo);
  await page.goto("/");
  const more = lead(page).getByRole("button", { name: "More like this" });
  const less = lead(page).getByRole("button", { name: "Less like this" });
  await less.click();
  await expect(less).toHaveAttribute("aria-pressed", "true");
  await expect(less).toHaveAttribute("aria-busy", "false");
  await more.click();
  await expect(more).toHaveAttribute("aria-pressed", "true");
  await expect(less).toHaveAttribute("aria-pressed", "false");
  await expect(more).toHaveAttribute("aria-busy", "false");
  await page.reload();
  await expect(lead(page).getByRole("button", { name: "More like this" })).toHaveAttribute("aria-pressed", "true");
});

test("the pressed vote, clicked again, is taken back", async ({ page }, testInfo) => {
  onlyOnDesktop(testInfo);
  await page.goto("/");
  const more = lead(page).getByRole("button", { name: "More like this" });
  if ((await more.getAttribute("aria-pressed")) !== "true") {
    await more.click();
    await expect(more).toHaveAttribute("aria-pressed", "true");
    await expect(more).toHaveAttribute("aria-busy", "false");
  }
  await more.click();
  await expect(more).toHaveAttribute("aria-pressed", "false");
  await expect(more).toHaveAttribute("aria-busy", "false"); // the API has answered
  await page.reload();
  for (const name of ["More like this", "Less like this"]) {
    await expect(lead(page).getByRole("button", { name })).toHaveAttribute("aria-pressed", "false");
  }
});

test("a vote that can't be sent says so, and the buttons still work", async ({ page }) => {
  await page.goto("/");
  const more = lead(page).getByRole("button", { name: "More like this" });
  const before = await more.getAttribute("aria-pressed");
  // Server actions are POSTs to the page: cut them off, as a lost connection would.
  await page.route("**/*", (route) => (route.request().method() === "POST" ? route.abort() : route.continue()));
  await more.click();
  await expect(lead(page).getByText("Not saved, try again")).toBeVisible();
  await expect(more).toHaveAttribute("aria-pressed", before); // the saved vote, not the one tried
  await expect(more).toHaveAttribute("aria-busy", "false");
});

test("Save works from the keyboard", async ({ page }, testInfo) => {
  onlyOnDesktop(testInfo);
  await page.goto("/");
  const save = lead(page).getByRole("button", { name: /^Save/ });
  const before = await save.getAttribute("aria-pressed");
  for (let i = 0; i < 40 && !(await save.evaluate((el) => el === document.activeElement)); i++) {
    await page.keyboard.press("Tab");
  }
  await expect(save).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(save).toHaveAttribute("aria-pressed", before === "true" ? "false" : "true");
  await expect(save).toHaveAttribute("aria-busy", "false");
  await page.keyboard.press("Enter"); // back as it was
  await expect(save).toHaveAttribute("aria-pressed", before);
  await expect(save).toHaveAttribute("aria-busy", "false");
});

test("search finds a paper by a word of its title, and opens it", async ({ page, request }) => {
  const front = await (await request.get(`${API}/digest`)).json();
  // The longest plain word of the top pick's title, e.g. "Benchmark".
  const word = front.relevant[0].title.split(/[^A-Za-z]+/).sort((a, b) => b.length - a.length)[0];
  await page.goto("/search");
  const box = page.getByRole("main").getByRole("searchbox");
  await expect(box).toBeFocused();
  await box.fill(word);
  await box.press("Enter");
  await expect(page).toHaveURL(new RegExp(`/search\\?q=${word}$`));
  await expect(page.getByText(/best matches first\.$/)).toBeVisible();
  await page.locator("article h3 a").first().click();
  await expect(page).toHaveURL(/\/items\/arxiv:/);
});

test("a search that finds nothing says what to try", async ({ page }) => {
  await page.goto("/search?q=zzqqxxnothing");
  await expect(page.getByText("No paper matches “zzqqxxnothing”")).toBeVisible();
});

test("the old digest address opens the front page", async ({ page }) => {
  await page.goto("/digest");
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByRole("heading", { level: 1, name: "For you" })).toBeVisible();
});

test.describe("at 360 px", () => {
  test.use({ viewport: { width: 360, height: 740 } });

  test("no home page scrolls sideways", async ({ page }) => {
    for (const path of ["/", "/saved", "/search?q=language"]) {
      await page.goto(path);
      await expect(page.locator("main h1")).toBeVisible();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, `${path} scrolls sideways`).toBeLessThanOrEqual(0);
    }
  });
});
