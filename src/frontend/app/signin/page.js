// URL: /signin  — Sign-in (wireframe screen 0).
// MS2 uses one built-in development user, so the sign-in buttons are shown
// but disabled. Real sign-in (Google, Microsoft, GitHub or email, via
// Firebase) comes in MS3.
import Link from "next/link";

const PROVIDERS = ["Google", "Microsoft", "GitHub", "email"];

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
      <p className="note">Sign-in comes in MS3. For now everyone uses a development account.</p>

      <Link href="/" className="button">Continue as development user →</Link>
    </section>
  );
}
