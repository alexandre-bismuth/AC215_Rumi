// URL: /saved — the papers the user saved (GET /saved), last saved first. The title shows at
// once; the papers load inside a <Suspense>, a skeleton until then.
import { Suspense } from "react";
import { GridSkeleton, PaperGrid } from "@/components/home/PaperCard";
import { dateName } from "@/components/home/format";
import { Button, EmptyState, Notice, Page, PageTitle } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";

export const metadata = { title: "Saved" };

export default function SavedPage() {
  return (
    <Page>
      <PageTitle lead="The papers you saved, last saved first.">Saved</PageTitle>
      <div className="mt-8">
        <Suspense fallback={<GridSkeleton />}>
          <SavedPapers />
        </Suspense>
      </div>
    </Page>
  );
}

async function SavedPapers() {
  const { status, data } = await apiGet("/saved");
  if (status === 401) {
    signInFirst("/saved");
  }
  if (!data) {
    return (
      <Notice
        tone="error"
        title="Your saved papers can't be loaded"
        action={<Button href="/saved" size="sm">Try again</Button>}
      >
        Rumi&apos;s server isn&apos;t answering. Try again in a minute.
      </Notice>
    );
  }
  if (data.items.length === 0) {
    return (
      <EmptyState title="Nothing saved yet" action={<Button href="/" size="sm">Go to your front page</Button>}>
        Save a paper from your front page or a search, and it stays here.
      </EmptyState>
    );
  }
  return <PaperGrid items={data.items} footnote={(item) => item.submitted_date && dateName(item.submitted_date)} />;
}
