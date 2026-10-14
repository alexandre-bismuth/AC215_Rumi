// URL: /items/<id>, e.g. /items/arxiv:2506.05176  — Item detail (wireframe screen 3).
// [id] in the folder name tells Next.js this part of the URL is a variable.
// Shell only: the paper's data from GET /items/{id} comes in ticket #6.
import Link from "next/link";

export default async function ItemPage({ params }) {
  // params holds the URL variables; decode turns "arxiv%3A2506.05176" back into "arxiv:2506.05176".
  const { id } = await params;
  const itemId = decodeURIComponent(id);

  return (
    <section>
      <Link href="/digest">← Today&apos;s papers</Link>
      <h1>Paper {itemId}</h1>
      <p className="note">Title, authors, &quot;Open on arXiv&quot; and &quot;How is this suggestion?&quot; come in ticket #6.</p>

      {/* Sections in the order of the wireframe. */}
      <h2>About this work</h2>
      <p className="placeholder">What it is, the key result, and why it matters.</p>

      <h2>How this relates to your work</h2>
      <p className="placeholder">Shown for &quot;Relevant to you&quot; papers only.</p>

      <h2>Abstract</h2>
      <p className="placeholder">The arXiv abstract, collapsed behind &quot;Show abstract&quot;.</p>

      <h2>Figures</h2>
      <p className="placeholder">One to three figures from the paper.</p>

      <h2 className="muted">Discussion — coming soon</h2>
    </section>
  );
}
