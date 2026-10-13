// URL: /  — Onboarding (wireframe screen 1).
// Shell only: the form is wired to POST /profile in ticket #4.
import Link from "next/link";

export default function OnboardingPage() {
  return (
    <section>
      <p className="note">Signed in as the development user</p>
      <h1>What are you working on?</h1>
      <p className="lead">
        Describe your research in a few sentences. Rumi uses this to pick
        papers for you each day.
      </p>
      <p className="placeholder">
        Research description and weekly-email choice come in ticket #4.
      </p>
      <Link href="/digest" className="button">Build my digest →</Link>
    </section>
  );
}
