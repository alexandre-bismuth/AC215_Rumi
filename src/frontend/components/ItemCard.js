// One paper on the digest: category and arXiv id, title (links to its detail page),
// authors, summary, and, for "Relevant to you", why it was picked.
import Link from "next/link";
import FeedbackButtons from "@/components/FeedbackButtons";
import MathText from "@/components/MathText";
import PendingHint from "@/components/PendingHint";
import { shortAuthors } from "@/lib/format";

export default function ItemCard({ item }) {
  return (
    <article className="card">
      <div className="card-top">
        <span className="tag">{item.category}</span>
        <span className="note">{item.id}</span>
        <FeedbackButtons itemId={item.id} saved={item.vote} />
      </div>
      <h3>
        <Link href={`/items/${item.id}`}><MathText text={item.title} /><PendingHint /></Link>
      </h3>
      <p className="note">{shortAuthors(item.authors)}</p>
      <p><MathText text={item.summary} /></p>
      {item.reason_short && (
        <p className="why">{item.reason_short}</p>
      )}
    </article>
  );
}
