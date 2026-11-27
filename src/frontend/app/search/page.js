// URL: /search?q=… — papers by title, author or topic, over every day Rumi has read
// (POST /search/papers). The top bar's search box opens it; its own form searches again. A plain
// GET form, so it works before any script loads.
import { Suspense } from "react";
import { GridSkeleton, PaperGrid } from "@/components/home/PaperCard";
import { countOf, dateName } from "@/components/home/format";
import { Button, EmptyState, Notice, Page, PageTitle } from "@/components/ui";
import { apiPost, signInFirst } from "@/lib/api";

export const metadata = { title: "Search" };

// The query from the URL: one value, trimmed, at most what the API takes.
function queryOf(params) {
  const q = Array.isArray(params.q) ? params.q[0] : params.q;
  return (q ?? "").trim().slice(0, 200);
}

export default async function SearchPage({ searchParams }) {
  const q = queryOf(await searchParams);
  return (
    <Page>
      <PageTitle lead="Papers by title, author or topic, from every day Rumi has read.">Search</PageTitle>
      <form role="search" action="/search" className="mt-6 flex max-w-2xl gap-2">
        <label htmlFor="search-page-q" className="sr-only">Search papers, topics and authors</label>
        <input
          id="search-page-q"
          name="q"
          type="search"
          defaultValue={q}
          autoFocus={!q}
          placeholder="Search papers, topics, authors"
          className="h-11 min-w-0 flex-1 rounded-md border border-edge bg-raised px-3 text-body text-ink placeholder:text-grey"
        />
        <Button type="submit" variant="primary">Search</Button>
      </form>
      {q && (
        <div className="mt-8">
          {/* key: a new query shows the skeleton again rather than the last query's papers. */}
          <Suspense key={q} fallback={<GridSkeleton />}>
            <Results q={q} />
          </Suspense>
        </div>
      )}
    </Page>
  );
}

async function Results({ q }) {
  let found;
  let status = 200;
  try {
    found = (await apiPost("/search/papers", { q })).items;
  } catch (error) {
    status = error.status;
  }
  if (status === 401) {
    signInFirst(`/search?q=${encodeURIComponent(q)}`);
  }
  if (!found) {
    return (
      <Notice
        tone="error"
        title="Search isn't working right now"
        action={<Button href={`/search?q=${encodeURIComponent(q)}`} size="sm">Try again</Button>}
      >
        Rumi&apos;s server isn&apos;t answering. Try again in a minute.
      </Notice>
    );
  }
  if (found.length === 0) {
    return (
      <EmptyState title={`No paper matches “${q}”`}>
        Try a word from a title, an author&apos;s last name, or a topic such as “speech recognition”.
      </EmptyState>
    );
  }
  return (
    <>
      <p role="status" className="mb-4 text-body text-grey">
        {countOf(found.length, "paper")}, best matches first.
      </p>
      <PaperGrid items={found} footnote={(item) => item.submitted_date && dateName(item.submitted_date)} />
    </>
  );
}
