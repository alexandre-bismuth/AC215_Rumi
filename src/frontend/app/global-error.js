// Shown when the frame itself (app/layout.js) fails, so app/error.js can't be shown inside it.
// It replaces the whole page, so it has its own <html> and <body>, and inline styles: the app's
// stylesheet comes with the layout.
"use client";

export default function GlobalError({ retry }) {
  return (
    <html lang="en">
      <body style={{ fontFamily: "system-ui, sans-serif", maxWidth: 560, margin: "4rem auto", padding: "0 1rem" }}>
        <h1>Rumi didn&apos;t load</h1>
        <p>Something failed while building the page. Try again in a few minutes.</p>
        <button type="button" onClick={() => retry()}>Try again</button>
      </body>
    </html>
  );
}
