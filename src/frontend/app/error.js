// Shown in place of a page that failed in a way the page itself doesn't handle (a bug, or an
// answer from the API it didn't expect). The top bar and footer stay. "use client": Next.js
// requires it, because retry() runs in the browser.
"use client";

import Link from "next/link";

export default function PageError({ retry }) {
  return (
    <section>
      <h1>This page didn&apos;t load</h1>
      <p className="placeholder error">
        Something failed while building it. Try again; if it fails again, come back in a few minutes.
      </p>
      <div className="actions">
        <button type="button" className="button" onClick={() => retry()}>Try again</button>
        <Link href="/digest">Today&apos;s papers</Link>
      </div>
    </section>
  );
}
