// /robots.txt: search engines may read the public pages; the rest needs a sign-in and holds one
// person's data, so they are asked to stay out. Read at request time: SITE_URL is set at run time.
export const dynamic = "force-dynamic";

export default function robots() {
  const site = process.env.SITE_URL || "http://localhost:3000";
  return {
    rules: {
      userAgent: "*",
      allow: "/",
      disallow: ["/account", "/email", "/items/", "/saved", "/search", "/topics", "/welcome", "/digest"],
    },
    sitemap: `${site}/sitemap.xml`,
  };
}
