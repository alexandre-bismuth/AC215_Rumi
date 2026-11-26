// URL: /welcome — Onboarding: describe your research. Lane A replaces this screen.
// The form (components/OnboardingForm.js) saves the profile with POST /profile, then opens the home.
import OnboardingForm from "@/components/OnboardingForm";
import { apiGet, signInFirst } from "@/lib/api";

export const metadata = { title: "Welcome" };

export default async function OnboardingPage() {
  // Who is signed in, and what they wrote last time (to edit it). Both may be missing.
  const [me, profile] = await Promise.all([apiGet("/me"), apiGet("/profile")]);
  if (me.status === 401) {
    signInFirst("/welcome");
  }

  return (
    <section>
      {me.data && <p className="note">Signed in as {me.data.email}</p>}
      <h1>What are you working on?</h1>
      <p className="lead">
        Describe your research in a few sentences. Rumi uses this to pick
        papers for you each day.
      </p>
      <OnboardingForm saved={profile.data} email={me.data?.email} />
    </section>
  );
}
