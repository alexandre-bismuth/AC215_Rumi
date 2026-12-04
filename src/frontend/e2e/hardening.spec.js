// What keeps the app safe: security headers, paper ids and the sandboxed email preview. In a real
// browser on the running app (make app). A vote whose call fails: home.spec.js.
import { expect, test } from "@playwright/test";

test("every page sends the security headers", async ({ request }) => {
  const headers = (await request.get("/about")).headers();
  expect(headers["x-content-type-options"]).toBe("nosniff");
  expect(headers["referrer-policy"]).toBe("strict-origin-when-cross-origin");
  expect(headers["content-security-policy"]).toBe("frame-ancestors 'none'; object-src 'none'; base-uri 'self'");
});

test("a paper address that isn't a paper's id is an unknown page", async ({ request }) => {
  // Another API route reached through the id, on the page and on its chat's route. (A broken
  // encoding, such as %E0%A4%A, is refused by Next.js itself before the page runs.)
  for (const path of ["/items/..%2Fprofile", "/items/arxiv:2506.05176%2F..%2F..%2Fme", "/items/..%2Fme/chat"]) {
    expect((await request.get(path)).status(), path).toBe(404);
  }
});

test("the email preview is sandboxed and fits a phone's screen", async ({ page, isMobile }) => {
  await page.goto("/email");
  const frame = page.getByTitle("Twice-weekly email");
  await expect(frame).toHaveAttribute("sandbox", "allow-popups allow-popups-to-escape-sandbox");
  const link = frame.contentFrame().getByRole("link").first();
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(link).toHaveAttribute("rel", "noopener noreferrer");
  if (isMobile) {
    expect((await frame.boundingBox()).height).toBeLessThan(page.viewportSize().height);
  }
});
