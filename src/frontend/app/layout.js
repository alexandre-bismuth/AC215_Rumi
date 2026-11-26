// The frame shared by every page: top bar, page content, footer.
// In Next.js, app/layout.js wraps all pages; each app/**/page.js is one URL.
import { Source_Sans_3, Source_Serif_4 } from "next/font/google";
import { cookies } from "next/headers";
import Link from "next/link";
import { Suspense } from "react";
import AccountMenu from "@/components/AccountMenu";
import NavLinks from "@/components/NavLinks";
import { SESSION_COOKIE, isApiUp } from "@/lib/api";
import "katex/dist/katex.min.css"; // the look of the math MathText renders
import "./globals.css";

// The design's two typefaces. next/font downloads them at build time and serves them with the app
// (no request to Google from the browser). Each sets a CSS variable, on <html> below, that the
// theme in globals.css maps to font-serif and font-sans. preload: false while no page uses them,
// so browsers don't download them for nothing.
const serif = Source_Serif_4({
  weight: ["400", "600"],
  variable: "--font-source-serif",
  preload: false,
});
const sans = Source_Sans_3({
  weight: ["400", "600"],
  variable: "--font-source-sans",
  preload: false,
});

export const metadata = {
  title: "Rumi",
  description: "Daily research papers picked for your work",
};

// Render on every request (not once at build time), so the API status
// in the footer is always current.
export const dynamic = "force-dynamic";

// The footer's API status. It waits for GET /health (up to 2 s), so it sits in a <Suspense>:
// the page is sent without waiting for it, and the status fills in when it is known.
async function ApiStatus() {
  const apiUp = await isApiUp();
  return (
    <span className={apiUp ? "status-ok" : "status-down"}>
      API {apiUp ? "connected" : "not reachable"}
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
      <body>
        <header className="topbar">
          <Link href="/" className="logo">Rumi</Link>
          <div className="topbar-end">
            <NavLinks />
            {/* Firebase's web key: sign-in is off without it (src/frontend/README.md). */}
            <AccountMenu apiKey={process.env.FIREBASE_API_KEY} sessionExpiry={session ? expiryOf(session) : null} />
          </div>
        </header>

        <main className="page">{children}</main>

        <footer className="footer">
          Rumi · AC215 project ·{" "}
          <Suspense fallback={<span>API status…</span>}>
            <ApiStatus />
          </Suspense>
        </footer>
      </body>
    </html>
  );
}
