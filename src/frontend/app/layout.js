// The frame shared by every page: top bar, page content, footer (ui-direction.md in the internal
// docs). In Next.js, app/layout.js wraps all pages; each app/**/page.js is one URL.
import { Source_Sans_3, Source_Serif_4 } from "next/font/google";
import { cookies } from "next/headers";
import Link from "next/link";
import { Suspense } from "react";
import AccountMenu from "@/components/AccountMenu";
import NavLinks from "@/components/NavLinks";
import SearchBox from "@/components/SearchBox";
import { SESSION_COOKIE, isApiUp } from "@/lib/api";
import "katex/dist/katex.min.css"; // the look of the math MathText renders
import "./globals.css";

// The design's two typefaces. next/font downloads them at build time and serves them with the app
// (no request to Google from the browser). Each sets a CSS variable, on <html> below, that the
// theme in globals.css maps to font-serif and font-sans.
const serif = Source_Serif_4({
  weight: ["400", "600"],
  subsets: ["latin"],
  variable: "--font-source-serif",
});
const sans = Source_Sans_3({
  weight: ["400", "600"],
  subsets: ["latin"],
  variable: "--font-source-sans",
});

// Each page sets its own title ("Saved"), shown as "Saved | Rumi"; the home has the default.
// metadataBase: the site's address, which share images and robots.txt need in full (SITE_URL is
// set by Compose and the deploy).
export const metadata = {
  metadataBase: new URL(process.env.SITE_URL || "http://localhost:3000"),
  title: { default: "Rumi", template: "%s | Rumi" },
  description: "Describe your research once. Each morning, Rumi picks the few new arXiv papers closest to it.",
};

// The browser's own colours (scroll bars, form controls) follow the dark theme.
export const viewport = { colorScheme: "dark", themeColor: "#0F1216" };

// Render on every request (not once at build time), so the API status
// in the footer is always current.
export const dynamic = "force-dynamic";

// The footer's API status. It waits for GET /health (up to 2 s), so it sits in a <Suspense>:
// the page is sent without waiting for it, and the status fills in when it is known. The class
// names are what the system tests look for.
async function ApiStatus() {
  const apiUp = await isApiUp();
  return (
    <span className={`inline-flex items-center gap-2 ${apiUp ? "status-ok" : "status-down text-red"}`}>
      <span aria-hidden="true" className={`size-2 rounded-full ${apiUp ? "bg-grey" : "bg-red"}`} />
      {apiUp ? "All systems working" : "Rumi's server isn't answering"}
    </span>
  );
}

// When the session cookie's token expires (its "exp", in seconds), read without checking it: the
// account menu only compares it with Firebase's current token. The token itself stays on the server.
function expiryOf(token) {
  try {
    return JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString()).exp;
  } catch {
    return null;
  }
}

export default async function RootLayout({ children }) {
  const session = (await cookies()).get(SESSION_COOKIE)?.value;

  return (
    <html lang="en" className={`${serif.variable} ${sans.variable}`}>
      <body className="flex min-h-screen flex-col bg-ground font-sans text-body text-ink antialiased">
        <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-3 focus:z-50 focus:rounded-md focus:bg-blue focus:px-4 focus:py-2 focus:text-ground">
          Skip to content
        </a>
        <header className="border-b border-line">
          <div className="mx-auto flex h-16 w-full max-w-[1280px] items-center gap-4 px-4 sm:gap-8 sm:px-10">
            <Link href="/" className="font-serif text-title font-semibold text-ink no-underline">Rumi</Link>
            <NavLinks className="hidden sm:flex" />
            <div className="ml-auto flex min-w-0 flex-1 items-center justify-end gap-3">
              <SearchBox />
              {/* Firebase's web key: sign-in is off without it (src/frontend/README.md). */}
              <AccountMenu apiKey={process.env.FIREBASE_API_KEY} sessionExpiry={session ? expiryOf(session) : null} />
            </div>
          </div>
          {/* On phones the page links get their own row, under the bar. */}
          <NavLinks className="overflow-x-auto border-t border-line px-4 sm:hidden" />
        </header>

        <main id="main" className="flex-1">{children}</main>

        <footer className="border-t border-line">
          <div className="mx-auto flex w-full max-w-[1280px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-6 text-meta text-grey sm:px-10">
            <span className="font-serif text-body font-semibold text-ink">Rumi</span>
            <span>Today’s arXiv papers, picked for your research.</span>
            <nav aria-label="Footer" className="flex gap-5 sm:ml-auto">
              <Link href="/about" className="text-grey hover:text-ink">About</Link>
              <Link href="/privacy" className="text-grey hover:text-ink">Privacy</Link>
              <Link href="/terms" className="text-grey hover:text-ink">Terms</Link>
            </nav>
            <Suspense fallback={<span>Checking the server…</span>}>
              <ApiStatus />
            </Suspense>
          </div>
        </footer>
      </body>
    </html>
  );
}
