// What anyone sees without signing in: the landing page, sign-in, privacy, terms, about, and the
// files browsers and search engines ask for.
import { expect, test } from "@playwright/test";

test("a signed-out visitor sees the landing page with a real example front page", async ({ context, page, baseURL }) => {
  // An expired sign-in: the API refuses it (401), as it refuses no sign-in on the live site.
  await context.addCookies([{ name: "rumi_session", value: "expired", url: baseURL }]);
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Today’s arXiv papers, picked for your research.");
  await expect(page.getByRole("heading", { name: "A real front page, from the example day" })).toBeVisible();
  await expect(page.getByText("Top pick.")).toBeVisible();
  await expect(page.getByRole("article")).toHaveCount(7); // the lead story and six more
  await page.getByRole("link", { name: "Build my digest" }).first().click();
  await expect(page).toHaveURL(/\/signin$/);
});

test("the sign-in page says what Rumi keeps, and links to privacy and terms", async ({ page }) => {
  await page.goto("/signin");
  await expect(page).toHaveTitle("Sign in | Rumi");
  await expect(page.getByRole("heading", { name: "Sign in to Rumi" })).toBeVisible();
  await expect(page.getByText("From your Google or GitHub account, Rumi keeps only your email address.")).toBeVisible();
  await page.getByRole("main").getByRole("link", { name: "Privacy" }).click();
  await expect(page.getByRole("heading", { name: "What Rumi keeps" })).toBeVisible();
});

for (const [path, title] of [["/privacy", "Privacy"], ["/terms", "Terms"], ["/about", "About"], ["/account", "Account"], ["/email", "Weekly email"]]) {
  test(`${path} has its own title`, async ({ page }) => {
    await page.goto(path);
    await expect(page).toHaveTitle(`${title} | Rumi`);
  });
}

test.describe("on a 360 px phone", () => {
  test.use({ viewport: { width: 360, height: 780 } });

  test("no page of lane D scrolls sideways", async ({ context, page, baseURL }) => {
    for (const path of ["/signin", "/privacy", "/terms", "/about", "/account", "/email", "/no-such-page"]) {
      await page.goto(path);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, `${path} scrolls sideways`).toBeLessThanOrEqual(0);
    }
    await context.addCookies([{ name: "rumi_session", value: "expired", url: baseURL }]);
    await page.goto("/"); // the landing page
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, "the landing page scrolls sideways").toBeLessThanOrEqual(0);
  });
});

test("browsers and search engines get the icons, share image, robots and sitemap", async ({ page, request }) => {
  const robots = await (await request.get("/robots.txt")).text();
  expect(robots).toContain("Disallow: /account");
  expect(await (await request.get("/sitemap.xml")).text()).toContain("/privacy</loc>");
  expect((await (await request.get("/manifest.webmanifest")).json()).name).toBe("Rumi");
  for (const file of ["/favicon.ico", "/icon.png", "/apple-icon.png", "/opengraph-image.png"]) {
    expect((await request.get(file)).status(), file).toBe(200);
  }
  await page.goto("/privacy");
  await expect(page.locator('meta[property="og:image"]')).toHaveAttribute("content", /opengraph-image/);
});
