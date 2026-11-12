// URL: /digest  — Daily digest (wireframe screen 2, ticket #5).
// Two sections from GET /digest, with no paper in both: "Must see" (the field's headlines)
// and "Relevant to you" (the papers closest to the user's research description).
import Link from "next/link";
import ItemCard from "@/components/ItemCard";
import { apiGet } from "@/lib/api";

// One section: its heading, then a card per paper, or a message when it's empty.
function Section({ title, subtitle, items, empty }) {
  return (
    <>
      <h2>{title}</h2>
      <p className="note">{subtitle}</p>
      {items.length === 0 ? (
        <p className="placeholder">{empty}</p>
      ) : (
        items.map((item) => <ItemCard key={item.id} item={item} />)
      )}
    </>
  );
}

export default async function DigestPage() {
  const { data: digest } = await apiGet("/digest");

  if (!digest) {
    return (
      <section>
        <h1>Today&apos;s papers</h1>
        <p className="placeholder error">The digest can&apos;t be loaded right now: the API isn&apos;t answering. Try again in a minute.</p>
      </section>
    );
  }

  return (
    <section>
      <h1>Today&apos;s papers</h1>
      <p className="note">
        {digest.date} · Ranked against your research description · <Link href="/">Edit</Link>
      </p>

      <Section
        title="Must see"
        subtitle="Today's headlines in your field (example papers until MS4)"
        items={digest.must_see}
        empty="No headlines today."
      />
      <Section
        title="Relevant to you"
        subtitle="Today's papers closest to your research description, closest first. Distant ones are left out."
        items={digest.relevant}
        empty={
          <>
            No paper today is close to your research, or you haven&apos;t described it yet.{" "}
            <Link href="/">Describe your research.</Link>
          </>
        }
      />

      <p className="note end">
        End of today&apos;s digest. Want different papers? <Link href="/">Edit your interests.</Link>
      </p>
    </section>
  );
}
