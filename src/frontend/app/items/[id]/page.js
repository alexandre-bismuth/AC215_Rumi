// URL: /items/<id>, e.g. /items/arxiv:2506.05176  — Item detail (wireframe screen 3, ticket #6).
// [id] in the folder name tells Next.js this part of the URL is a variable.
// No loading.js here: it would send the page before the API says whether the paper exists, and
// an unknown paper would then answer 200 instead of 404. Links here show a PendingHint instead.
import Link from "next/link";
import { notFound } from "next/navigation";
import FeedbackButtons from "@/components/FeedbackButtons";
import MathText from "@/components/MathText";
import { apiGet } from "@/lib/api";
import { shortAuthors } from "@/lib/format";

export default async function ItemPage({ params }) {
  // params holds the URL variables; decode turns "arxiv%3A2506.05176" back into "arxiv:2506.05176".
  const { id } = await params;
  const itemId = decodeURIComponent(id);
  const { status, data: item } = await apiGet(`/items/${itemId}`);

  if (status === 404) {
    notFound(); // shows app/not-found.js
  }
  if (!item) {
    return (
      <section>
        <Link href="/digest">← Today&apos;s papers</Link>
        <p className="placeholder error">
          This paper can&apos;t be loaded: Rumi&apos;s server isn&apos;t answering.{" "}
          <a href={`/items/${itemId}`}>Try again</a> in a minute.
        </p>
      </section>
    );
  }

  const arxivUrl = `https://arxiv.org/abs/${item.id.replace("arxiv:", "")}`;

  return (
    <section>
      <Link href="/digest">← Today&apos;s papers</Link>
      <p className="note top-line">
        <span className="tag">{item.category}</span> {item.id}
        {item.submitted_date && <> · Submitted {item.submitted_date}</>}
      </p>
      <h1 className="paper-title"><MathText text={item.title} /></h1>
      <p>{shortAuthors(item.authors)}</p>

      <div className="actions">
        <a href={arxivUrl} className="button" target="_blank" rel="noreferrer">Open on arXiv ↗</a>
        <FeedbackButtons itemId={item.id} saved={item.vote} label="How is this suggestion?" />
      </div>

      <h2>About this work</h2>
      <p><MathText text={item.description} /></p>

      {/* Only papers picked for this user ("Relevant to you") have one. */}
      {item.reason_long && (
        <div className="why">
          <h2>Closest passage to your description</h2>
          <p><MathText text={item.reason_long} /></p>
        </div>
      )}

      {/* <details> is collapsed until clicked: no JavaScript needed. */}
      <details className="abstract">
        <summary>Show abstract</summary>
        <p><MathText text={item.abstract} /></p>
      </details>

      {/* Only figures with a url can be shown; some have only a local file for now. */}
      {item.figures.some((figure) => figure.url) && (
        <>
          <h2>Figures</h2>
          <div className="figures">
            {item.figures
              .filter((figure) => figure.url)
              .map((figure) => (
                <figure key={figure.url}>
                  {/* Shown straight from arXiv in MS2, so Next.js's own image optimizer isn't used. */}
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={figure.url} alt={figure.caption ?? "Figure from the paper"} />
                  {figure.caption && <figcaption>{figure.caption}</figcaption>}
                </figure>
              ))}
          </div>
        </>
      )}

      <h2 className="muted">Discussion — coming soon</h2>
      <p className="note">Discussion from Hacker News, Bluesky and OpenReview will appear here.</p>
    </section>
  );
}
