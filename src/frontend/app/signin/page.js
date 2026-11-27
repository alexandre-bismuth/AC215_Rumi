// URL: /signin — sign in with Google or GitHub, through Firebase. Pages send visitors here when the
// API answers 401, with ?next= the page to come back to.
// Without a Firebase key (FIREBASE_API_KEY), sign-in is off: on a laptop, everyone is the
// development user. That option shows only when the API allows it (GET /health: sign_in).
import Link from "next/link";
import SignInButtons from "@/components/signin/SignInButtons";
import { Notice } from "@/components/ui";
import { apiGet } from "@/lib/api";

export const metadata = {
  title: "Sign in",
  description: "Sign in to Rumi with Google or GitHub to get today’s hottest signals, without the clutter, picked for you.",
};

export default async function SignInPage({ searchParams }) {
  const { next } = await searchParams;
  const apiKey = process.env.FIREBASE_API_KEY;
  const { data: health } = await apiGet("/health");

  return (
    <div className="mx-auto flex w-full max-w-[400px] flex-col gap-8 px-4 py-16 sm:py-24">
      <div className="flex flex-col gap-2">
        <h1 className="font-serif text-headline font-normal leading-tight">Sign in to Rumi</h1>
        <p className="text-body text-grey">Today’s hottest signals, without the clutter, picked for you.</p>
      </div>

      {apiKey ? (
        <SignInButtons apiKey={apiKey} next={next} />
      ) : (
        <Notice title="Sign-in isn’t set up on this copy of Rumi.">It has no Firebase key.</Notice>
      )}
      {health?.sign_in === "optional" && (
        <p className="text-body text-grey">
          On this copy you can also <Link href="/" className="text-ink underline">continue as the development user</Link>.
        </p>
      )}

      <p className="border-t border-line pt-6 text-meta text-grey">
        From your Google or GitHub account, Rumi keeps only your email address. See{" "}
        <Link href="/privacy" className="text-ink underline">privacy</Link> and{" "}
        <Link href="/terms" className="text-ink underline">terms</Link>.
      </p>
    </div>
  );
}
