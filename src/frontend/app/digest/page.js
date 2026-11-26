// URL: /digest  — Daily digest (wireframe screen 2, ticket #5).
// Two sections from GET /digest, with no paper in both: "Must see" (the field's headlines)
// and "Relevant to you" (the papers closest to the user's research description).
// While the API answers, Next.js shows digest/loading.js.
import Link from "next/link";
import ItemCard from "@/components/ItemCard";
import PendingHint from "@/components/PendingHint";
import { apiGet, signInFirst } from "@/lib/api";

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

// A link to onboarding, which has no loading screen: the dot shows it is opening.
function EditLink({ children }) {
  return <Link href="/">{children}<PendingHint /></Link>;
}

export default async function DigestPage() {
  // The profile only says which empty message "Relevant to you" needs: 404 means none yet.
  const [{ status, data: digest }, profile] = await Promise.all([apiGet("/digest"), apiGet("/profile")]);
  if (status === 401) {
    signInFirst("/digest");
  }

  if (!digest) {
    return (
      <section>
        <h1>Today&apos;s papers</h1>
        <p className="placeholder error">
          The digest can&apos;t be loaded: Rumi&apos;s server isn&apos;t answering.{" "}
          <a href="/digest">Try again</a> in a minute.
        </p>
      </section>
    );
  }

  return (
    <section>
      <h1>Today&apos;s papers</h1>
      <p className="note">
        {digest.date} · Ranked against your research description · <EditLink>Edit</EditLink>
      </p>

      <Section
        title="Must see"
        subtitle="Today's headlines in your field. For now, a fixed set of example papers."
        items={digest.must_see}
        empty="No headlines today."
      />
      <Section
        title="Relevant to you"
        subtitle="Today's papers closest to your research description, closest first. Distant ones are left out."
        items={digest.relevant}
        empty={
          profile.status === 404 ? (
            <>Rumi picks these from your research description. <EditLink>Describe your research</EditLink></>
          ) : (
            <>No paper today is close to your research description. <EditLink>Describe it more broadly</EditLink>, or come back tomorrow.</>
          )
        }
      />

      <p className="note end">
        End of today&apos;s digest. Want different papers? <EditLink>Edit your interests</EditLink>
      </p>
    </section>
  );
}
