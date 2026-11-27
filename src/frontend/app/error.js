// Shown in place of a page that failed in a way the page itself doesn't handle (a bug, or an
// answer from the API it didn't expect). The top bar and footer stay. "use client": Next.js
// requires it, because retry() runs in the browser.
"use client";

import { Button, Page, PageTitle } from "@/components/ui";

export default function PageError({ retry }) {
  return (
    <Page narrow>
      <div role="alert" className="flex flex-col items-start gap-6 py-16">
        <PageTitle lead="Something failed while building it. Try again; if it fails again, come back in a few minutes.">
          This page didn’t load
        </PageTitle>
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="primary" onClick={() => retry()}>Try again</Button>
          <Button href="/">Back to Rumi</Button>
        </div>
      </div>
    </Page>
  );
}
