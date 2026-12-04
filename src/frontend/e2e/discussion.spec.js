// The item page's discussion (components/home/Discussion.js). Its calls (GET and POST
// /items/<id>/discussion) are answered by the test in the browser, so no posts or Gemini key are
// needed. The paper is a "Must see" one, in the app in both search modes.
import { expect, test } from "@playwright/test";

const PAPER = "/items/arxiv:2501.12948";

const post = (id, fields) => ({
  id, source: "bluesky", source_name: "Bluesky", kind: "post", title: "", text: "", url: `https://bsky.app/${id}`,
  link: "https://arxiv.org/abs/2501.12948", author: null, points: null, comments: null,
  published_at: "2026-10-12T10:00:00Z", ...fields,
});
const POSTS = [
  post("hn:1", { source: "hn", source_name: "Hacker News", title: "DeepSeek-R1", points: 494, comments: 147, url: "https://news.ycombinator.com/item?id=1" }),
  post("bluesky:a", { text: "<b>Excellent</b> paper, $x$ and all.", author: "ada.bsky.social", points: 1, url: "javascript:alert(1)" }),
];

// The chat beside it is answered as unavailable: this spec is about the discussion alone, and the
// real chat's database calls made it flaky under load.
test.beforeEach(async ({ page }) => {
  await page.route("**/items/*/chat", (route) => route.fulfill({ status: 503, json: { detail: "Not in this test" } }));
});

// Answers the section's calls: GET with `first`, POST with `written`; returns the methods asked.
// GET may come twice (React runs effects twice in development); a POST must come at most once.
async function mockDiscussion(page, first, written) {
  const asked = [];
  await page.route("**/items/*/discussion", (route) => {
    asked.push(route.request().method());
    return route.fulfill({ json: route.request().method() === "GET" ? first : written });
  });
  return asked;
}

test("the summary is written on first open, then the posts follow as plain text", async ({ page }) => {
  const summary = "One reader praises it; another asks about the <i>reward</i>.";
  const asked = await mockDiscussion(page, { summary: null, pending: true, posts: POSTS }, { summary, pending: false, posts: POSTS });
  await page.goto(PAPER);
  const section = page.getByRole("region", { name: "Discussion" });
  await expect(section.getByText(summary)).toBeVisible(); // as written, never as HTML
  expect(asked.filter((method) => method === "POST")).toHaveLength(1);
  await expect(section.getByText("Hacker News · 494 points · 147 comments · 12 Oct 2026")).toBeVisible();
  await expect(section.getByText("Bluesky · ada.bsky.social · 1 like · 12 Oct 2026")).toBeVisible();
  await expect(section.getByText("<b>Excellent</b> paper, $x$ and all.")).toBeVisible();
  // Only web addresses become links.
  await expect(section.getByRole("link", { name: "Open on Hacker News" })).toHaveAttribute("href", "https://news.ycombinator.com/item?id=1");
  await expect(section.getByRole("link", { name: "Open on Bluesky" })).toHaveCount(0);
});

test("a stored summary is shown without asking Gemini", async ({ page }) => {
  const asked = await mockDiscussion(page, { summary: "Stored.", pending: false, posts: POSTS });
  await page.goto(PAPER);
  await expect(page.getByRole("region", { name: "Discussion" }).getByText("Stored.")).toBeVisible();
  expect(asked).not.toContain("POST");
});

test("when the summary can't be written now, the posts stay and the placeholder goes", async ({ page }) => {
  const first = { summary: null, pending: true, posts: POSTS };
  await mockDiscussion(page, first, first); // another call holds it, or Gemini failed
  await page.goto(PAPER);
  const section = page.getByRole("region", { name: "Discussion" });
  await expect(section.getByText("DeepSeek-R1")).toBeVisible();
  await expect(section.getByRole("status")).toHaveCount(0);
});

test("an item nobody discussed has no discussion section", async ({ page }) => {
  await mockDiscussion(page, { summary: null, pending: false, posts: [] });
  const answered = page.waitForResponse("**/items/*/discussion");
  await page.goto(PAPER);
  await answered;
  await expect(page.getByRole("heading", { name: "In short" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Discussion" })).toHaveCount(0);
});
