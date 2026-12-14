// The signed-in front page, rendered at / by app/page.js: the user's picks of the last 4 editions
// (GET /digest), a lead story then a grid, with the sources and the user's topics as filters.
// Older picks, kept while people still talk about them, say which day they are from.
// Filters are links (/?topic=…, /?source=…), so they work before any script loads and can be
// shared. The picks load inside a <Suspense>: the page's frame shows at once, a skeleton until
// then, and "Your digest is being built" when that takes more than a second (DigestLoading.js).
import Link from "next/link";
import { Suspense } from "react";
import { Button, EmptyState, Notice, Page, PageTitle, Skeleton } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";
import DigestLoading from "./DigestLoading";
import LeadStory from "./LeadStory";
import { PaperGrid } from "./PaperCard";
import WriteTexts from "./WriteTexts";
import { countOf, dayName, listOf } from "./format";

// Sources Rumi will add, shown as "soon" next to the working filters: not links, not buttons.
const COMING = ["Repos", "Discussions"];

export default async function Home({ searchParams }) {
  const { source, topic } = (await searchParams) ?? {};
  return (
    <Page>
      <Suspense fallback={<DigestLoading><HomeSkeleton /></DigestLoading>}>
        <FrontPage source={source} topic={topic} />
      </Suspense>
    </Page>
  );
}

// The filters set, as a query string: "?topic=cs.CL", or "" for none.
function query(filters) {
  const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => value));
  return params.size ? `?${params}` : "";
}

// The front page's address with these filters, e.g. "/?topic=cs.CL".
function filterHref(filters) {
  return `/${query(filters)}`;
}

async function FrontPage({ source, topic }) {
  const { status, data: page } = await apiGet(`/digest${query({ source, topic })}`);
  if (status === 401) {
    signInFirst("/");
  }
  if (!page) {
    return (
      <Titled>
        <Notice
          tone="error"
          title="Your front page can't be loaded"
          action={<Button href="/" size="sm">Try again</Button>}
        >
          Rumi&apos;s server isn&apos;t answering. Try again in a minute.
        </Notice>
      </Titled>
    );
  }
  if (!page.has_profile) {
    return (
      <Titled>
        <EmptyState
          title="Describe your research to get your picks"
          action={<Button href="/welcome" variant="primary">Describe your research</Button>}
        />
      </Titled>
    );
  }

  const total = page.sources.reduce((sum, s) => sum + s.count, 0);
  const [lead, ...rest] = page.relevant;
  const day = dayName(page.date);
  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-4">
        <PageTitle lead={total ? `${day}. ${countOf(total, "pick")} from ${listOf(page.sources.map((s) => s.name))}, closest to your research first.` : day}>
          For you
        </PageTitle>
        {total > 0 && <SourceFilters sources={page.sources} source={source} topic={topic} />}
      </div>

      <div className="mt-8 grid gap-8 lg:grid-cols-[minmax(0,1fr)_260px]">
        {lead ? <LeadStory item={lead} today={page.date} /> : <NoPicks filtered={total > 0} />}
        <TopicsToday topics={page.topics} source={source} topic={topic} />
      </div>

      {rest.length > 0 && (
        <section aria-labelledby="more-for-you" className="mt-12">
          <h2 id="more-for-you" className="mb-4 text-body font-semibold">More for you</h2>
          <PaperGrid items={rest} today={page.date} />
        </section>
      )}
      {lead && (
        <p className="mt-12 text-body text-grey">
          You&apos;re up to date. Tomorrow&apos;s picks arrive in the morning.
        </p>
      )}
      <WriteTexts ids={page.texts_pending} />
    </>
  );
}

// The page's title over a message that takes the place of the picks.
function Titled({ children }) {
  return (
    <>
      <PageTitle>For you</PageTitle>
      <div className="mt-8">{children}</div>
    </>
  );
}

// "All sources", then one filter per source that has picks today, then the sources to come.
function SourceFilters({ sources, source, topic }) {
  const chip = "h-10 items-center rounded-full border px-4 text-body no-underline transition-colors";
  const look = (on) => (on ? "border-ink bg-ink font-semibold text-ground" : "border-edge text-ink hover:border-ink");
  const choices = [{ id: undefined, name: "All sources" }, ...sources];
  return (
    <nav aria-label="Sources" className="flex flex-wrap gap-2">
      {choices.map(({ id, name }) => (
        <Link
          key={name}
          href={filterHref({ source: id, topic })}
          scroll={false}
          aria-current={source === id ? "true" : undefined}
          className={`inline-flex ${chip} ${look(source === id)}`}
        >
          {name}
        </Link>
      ))}
      {COMING.map((name) => (
        // Not on phones, where they would take a second row.
        <span key={name} className={`${chip} hidden border-dashed border-edge text-grey sm:inline-flex`}>{name}, soon</span>
      ))}
    </nav>
  );
}

// The topics the user follows, each with how many of today's picks are on it. A topic with
// picks filters the page to them.
function TopicsToday({ topics, source, topic }) {
  return (
    <aside aria-labelledby="topics-today" className="flex min-w-0 flex-col gap-4">
      <h2 id="topics-today" className="text-body font-semibold">Your topics today</h2>
      {topics.length === 0 ? (
        <p className="text-body text-grey">Follow topics to see how many of today&apos;s picks are on each.</p>
      ) : (
        <ul className="flex flex-col">
          {topics.map((t) => (
            <li key={t.id} className="flex items-baseline justify-between gap-4 border-t border-line py-3 last:border-b">
              {t.count > 0 ? (
                <Link
                  href={filterHref({ source, topic: t.id })}
                  scroll={false}
                  aria-current={topic === t.id ? "true" : undefined}
                  className={`text-body no-underline hover:text-blue ${topic === t.id ? "font-semibold text-ink underline underline-offset-4" : "text-ink"}`}
                >
                  {t.name}
                </Link>
              ) : (
                <span className="text-body text-grey">{t.name}</span>
              )}
              <span className="text-body text-grey tabular-nums">{t.count}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="flex flex-wrap gap-x-5 gap-y-2 text-body">
        {topic && <Link href={filterHref({ source })} scroll={false} className="text-ink underline underline-offset-4">All your picks</Link>}
        <Link href="/topics" className="text-ink underline underline-offset-4">{topics.length ? "Add a topic" : "Choose topics"}</Link>
      </div>
    </aside>
  );
}

// Where the lead story would be, when there is none: a filter left nothing, or no paper today
// came close enough to the user's research (search_client.py's MIN_SCORE).
function NoPicks({ filtered }) {
  if (filtered) {
    return (
      <EmptyState
        title="None of today's picks match this filter"
        action={<Button href="/" size="sm">All your picks</Button>}
      />
    );
  }
  return (
    <EmptyState
      title="No item today is close to your research"
      action={<Button href="/topics" size="sm">Follow more topics</Button>}
    >
      Some days have none. New items arrive each morning.
    </EmptyState>
  );
}

// The front page's shape while the picks load: title, lead story, topics, grid.
function HomeSkeleton() {
  return (
    <div role="status">
      <span className="sr-only">Loading your front page</span>
      <PageTitle>For you</PageTitle>
      <Skeleton className="mt-3 h-4 w-80 max-w-full" />
      <div className="mt-8 grid gap-8 lg:grid-cols-[minmax(0,1fr)_260px]">
        <Skeleton className="h-80" />
        <div className="flex flex-col gap-3">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
          <Skeleton className="h-10" />
        </div>
      </div>
      <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Skeleton className="h-56" />
        <Skeleton className="h-56" />
        <Skeleton className="h-56" />
      </div>
    </div>
  );
}
