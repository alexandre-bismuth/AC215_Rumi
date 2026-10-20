// URL: /  — Onboarding (wireframe screen 1, ticket #4).
// The form calls the saveProfile server action, which POSTs /profile and opens the digest.
import { saveProfile } from "@/app/actions";
import TimezoneField from "@/components/TimezoneField";
import { apiGet } from "@/lib/api";

export default async function OnboardingPage({ searchParams }) {
  // Who is signed in, and what they wrote last time (to edit it). Both may be missing.
  const [me, profile] = await Promise.all([apiGet("/me"), apiGet("/profile")]);
  const saved = profile.data;
  const { error } = await searchParams; // set by saveProfile when saving failed

  return (
    <section>
      {me.data && <p className="note">Signed in as {me.data.email}</p>}
      <h1>What are you working on?</h1>
      <p className="lead">
        Describe your research in a few sentences. Rumi uses this to pick
        papers for you each day.
      </p>

      {error && (
        <p className="placeholder error">
          Not saved: the description was empty or the API isn&apos;t answering. Try again.
        </p>
      )}
      <form action={saveProfile} className="form">
        <label htmlFor="interests">Research focus &amp; methodology</label>
        <textarea
          id="interests"
          name="interests"
          rows={6}
          required
          maxLength={2000}
          defaultValue={saved?.interests ?? ""}
          placeholder="e.g. I work on contrastive learning for scientific document retrieval, mostly embedding models and evaluation on small labelled datasets."
        />

        <label className="checkbox">
          <input type="checkbox" name="weekly_email" defaultChecked={saved?.weekly_email ?? true} />
          Send me a weekly email of my top papers
        </label>
        <p className="note">Sent Mondays at 8:30 your time{me.data ? `, to ${me.data.email}` : ""}.</p>

        <TimezoneField />
        <button type="submit" className="button">Build my digest →</button>
      </form>
    </section>
  );
}
