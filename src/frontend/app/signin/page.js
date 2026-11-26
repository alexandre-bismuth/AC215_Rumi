// URL: /signin  — Sign-in (wireframe screen 0), with Google or GitHub through Firebase.
// Pages send visitors here when the API answers 401, with ?next= the page to come back to.
// Without a Firebase key (FIREBASE_API_KEY), sign-in is off: on a laptop, everyone is the
// development user. That option shows only when the API allows it (GET /health: sign_in).
import Link from "next/link";
import SignInButtons from "@/components/SignInButtons";
import { apiGet } from "@/lib/api";

export default async function SignInPage({ searchParams }) {
  const { next } = await searchParams;
  const apiKey = process.env.FIREBASE_API_KEY;
  const { data: health } = await apiGet("/health");

  return (
    <section className="narrow">
      <h1>Sign in to Rumi</h1>
      <p className="lead">Daily research papers picked for your work.</p>

      {apiKey ? (
        <SignInButtons apiKey={apiKey} next={next} />
      ) : (
        <p className="placeholder">Sign-in isn&apos;t set up on this copy of Rumi: it has no Firebase key.</p>
      )}
      {health?.sign_in === "optional" && (
        <p className="note">
          On this copy you can also <Link href="/">continue as the development user</Link>.
        </p>
      )}
    </section>
  );
}
