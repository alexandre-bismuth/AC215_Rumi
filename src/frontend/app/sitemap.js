// /sitemap.xml: the pages anyone can open without signing in.
export const dynamic = "force-dynamic";

export default function sitemap() {
  const site = process.env.SITE_URL || "http://localhost:3000";
  return ["", "/about", "/signin", "/privacy", "/terms"].map((path) => ({ url: `${site}${path}` }));
}
