// Shown when the frame itself (app/layout.js) fails, so app/error.js can't be shown inside it.
// It replaces the whole page, so it has its own <html> and <body> and imports the stylesheet
// itself. The fonts come with the layout: the browser's own serif and sans stand in.
"use client";

import "./globals.css";

export default function GlobalError({ retry }) {
  return (
    <html lang="en">
      <body className="bg-ground font-sans text-body text-ink antialiased">
        <title>Rumi didn’t load</title>
        <main role="alert" className="mx-auto flex max-w-[560px] flex-col items-start gap-4 px-4 py-24">
          <p className="font-serif text-title font-semibold">Rumi</p>
          <h1 className="font-serif text-headline leading-tight">Rumi didn’t load</h1>
          <p className="text-grey">Something failed while building the page. Try again in a few minutes.</p>
          <button type="button" onClick={() => retry()} className="mt-2 h-11 rounded-md bg-blue px-5 font-semibold text-ground hover:bg-ink">
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}
