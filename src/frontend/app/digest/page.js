// URL: /digest  — Daily digest (wireframe screen 2).
// Two sections, with no paper in both. Shell only: the papers from
// GET /digest come in ticket #5.
import Link from "next/link";

export default function DigestPage() {
  return (
    <section>
      <h1>Today&apos;s papers</h1>
      <p className="note">
        Ranked against your research description · <Link href="/">Edit</Link>
      </p>

      <h2>Must see</h2>
      <p className="note">Today&apos;s headlines in your field</p>
      <p className="placeholder">Headline cards come in ticket #5.</p>

      <h2>Relevant to you</h2>
      <p className="note">Papers matched to your research today</p>
      <p className="placeholder">
        Paper cards, each with &quot;Why this is for you&quot;, come in ticket #5.
      </p>
      {/* Example link so the detail page can be reached before #5 exists. */}
      <Link href="/items/arxiv:2506.05176">Example paper →</Link>
    </section>
  );
}
