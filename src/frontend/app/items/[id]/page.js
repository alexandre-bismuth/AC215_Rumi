// URL: /items/<id>, e.g. /items/arxiv:2506.05176: one paper, and "Ask Rumi", its chat, beside it.
// [id] in the folder name tells Next.js this part of the URL is a variable.
// No loading.js here: it would send the page before the API says whether the paper exists, and
// an unknown paper would then answer 200 instead of 404. The chat loads in the browser instead,
// so the page waits only for the paper and its related papers (Postgres, never Gemini).
import Link from "next/link";
import { notFound } from "next/navigation";
import { cache } from "react";
import ChatPanel from "@/components/chat/Chat";
import MathText from "@/components/MathText";
import MoreLess from "@/components/home/MoreLess";
import SaveButton from "@/components/home/SaveButton";
import { Button, Icon, Notice, Page } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";
import { shortAuthors } from "@/lib/format";
import { checkItemId } from "@/lib/ids";

// The paper, fetched once per request for both the page and its title: cache() keeps the answer.
const getItem = cache((itemId) => apiGet(`/items/${encodeURIComponent(itemId)}`));

// The paper's id in the URL ("arxiv%3A2506.05176" decodes to "arxiv:2506.05176"), checked before
// it goes into an API path (lib/ids.js): anything else is an unknown page, app/not-found.js.
async function idFrom(params) {
  return checkItemId((await params).id) ?? notFound();
}

// The browser tab's title: the paper's ("<title> | Rumi", app/layout.js), without the dollar signs
// around its math, which a tab can't render: "Evo$^2$" shows as "Evo^2".
export async function generateMetadata({ params }) {
  const { data: item } = await getItem(await idFrom(params));
  return { title: item?.title.replace(/\$/g, "") ?? "Paper" };
}

// "5 June 2025". UTC: the date is arXiv's, not the reader's.
const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });

export default async function ItemPage({ params }) {
  // params holds the URL variables.
  const itemId = await idFrom(params);
  const [{ status, data: item }, { data: related }] = await Promise.all([
    getItem(itemId),
    apiGet(`/items/${encodeURIComponent(itemId)}/related`),
  ]);

  if (status === 401) {
    signInFirst(`/items/${itemId}`);
  }
  if (status === 404) {
    notFound(); // shows app/not-found.js
  }
  if (!item) {
    return (
      <Page narrow>
        <Notice tone="error" title="This paper can't be loaded: Rumi's server isn't answering." action={
          <Button href={`/items/${itemId}`}>Try again</Button>
        }>
          It usually comes back within a minute.
        </Notice>
      </Page>
    );
  }

  const arxivId = item.id.replace("arxiv:", "");
  const headline = item.headline; // written for skimming by Gemini; the title until then (home.py)
  const figure = item.figures.find((f) => f.url);
  const meta = [`arXiv ${item.category}`, shortAuthors(item.authors), item.submitted_date && `submitted ${DAY.format(new Date(item.submitted_date))}`];

  return (
    // @container: the layout follows the width it is given, not the window's.
    <Page className="@container">
      <div className="flex flex-col gap-10 @min-[60rem]:flex-row @min-[60rem]:items-start">
        <article className="flex min-w-0 flex-1 flex-col gap-6">
          <Link href="/" className="inline-flex items-center gap-1 self-start text-meta text-grey hover:text-ink">
            <Icon name="back" size={14} /> Back to For you
          </Link>

          <header className="flex flex-col gap-2.5">
            <p className="text-meta text-grey">{meta.filter(Boolean).join(", ")}</p>
            <h1 className="font-serif text-headline font-semibold leading-tight"><MathText text={headline} /></h1>
            {/* The paper's own title always shows under a rewritten headline. */}
            {headline !== item.title && <p className="text-grey">Paper: <MathText text={item.title} /></p>}
          </header>

          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <Button href={`https://arxiv.org/abs/${arxivId}`} target="_blank" rel="noreferrer">
              Open on arXiv <Icon name="external" size={14} />
            </Button>
            <SaveButton itemId={item.id} saved={item.saved} />
            <MoreLess itemId={item.id} vote={item.vote} />
            {/* On phones the chat is below the paper: a way to it. */}
            <a href="#chat" className="text-ink underline @min-[60rem]:hidden">Ask Rumi about it</a>
          </div>

          {figure && (
            <figure className="flex flex-col gap-2">
              {/* Shown straight from its URL: Next.js's own image optimizer isn't used. */}
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={figure.url} alt={figure.caption ?? "The paper's first figure"} className="max-h-[420px] w-full rounded bg-raised object-contain" />
              <figcaption className="text-meta text-grey">{figure.caption ?? "Figure 1, from the paper"}</figcaption>
            </figure>
          )}

          {/* Only the user's picks say why: a topic they follow, or their description. */}
          {item.why && (
            <section aria-labelledby="why" className="rounded-md bg-raised px-4.5 py-4">
              <h2 id="why" className="font-semibold">Why it&apos;s here</h2>
              <p className="mt-1">{item.why}</p>
            </section>
          )}

          <section aria-labelledby="short" className="flex flex-col gap-2">
            <h2 id="short" className="text-title font-semibold">In short</h2>
            <p className="max-w-[68ch]"><MathText text={item.summary} /></p>
            {/* <details> is collapsed until clicked: no JavaScript needed. */}
            <details className="mt-1 max-w-[68ch]">
              <summary className="cursor-pointer text-grey hover:text-ink">Show the abstract</summary>
              <p className="mt-2"><MathText text={item.abstract} /></p>
            </details>
          </section>

          {related?.length > 0 && (
            <section aria-labelledby="related" className="flex flex-col">
              <h2 id="related" className="mb-2 text-title font-semibold">Related papers from the same day</h2>
              <ul className="border-b border-line">
                {related.map((paper) => (
                  <li key={paper.id} className="border-t border-line">
                    <Link href={`/items/${paper.id}`} className="block py-3 hover:underline">
                      <MathText text={paper.title} />
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </article>

        <div id="chat" className="scroll-mt-4 @min-[60rem]:sticky @min-[60rem]:top-6 @min-[60rem]:w-[26rem] @min-[60rem]:shrink-0 @min-[76rem]:w-[30rem]">
          <ChatPanel itemId={item.id} />
        </div>
      </div>
    </Page>
  );
}
