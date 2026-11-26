// The frame shared by every page: top bar, page content, footer.
// In Next.js, app/layout.js wraps all pages; each app/**/page.js is one URL.
import Link from "next/link";
import { Suspense } from "react";
import NavLinks from "@/components/NavLinks";
import { isApiUp } from "@/lib/api";
import "katex/dist/katex.min.css"; // the look of the math MathText renders
import "./globals.css";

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

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>
        <header className="topbar">
          <Link href="/" className="logo">Rumi</Link>
          <NavLinks />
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
