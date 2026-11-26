// URL: /signin  — Sign-in (wireframe screen 0).
// Sign-in isn't switched on yet: everyone uses one built-in development user, so the Google and
// GitHub buttons (the two providers turned on in Firebase) are shown but disabled.
import Link from "next/link";

const PROVIDERS = ["Google", "GitHub"];

export default function SignInPage() {
  return (
    <section className="narrow">
      <h1>Sign in to Rumi</h1>
      <p className="lead">Daily research papers picked for your work.</p>

      {PROVIDERS.map((name) => (
        <button key={name} className="provider" disabled>
          Continue with {name}
        </button>
      ))}
      <p className="note">Sign-in isn&apos;t switched on yet. Everyone uses the development account.</p>

      <Link href="/" className="button">Continue as development user →</Link>
    </section>
  );
}
