// URL: / — what a visitor sees here depends on who they are:
// - signed out (the live site needs a sign-in): the landing page (components/landing, lane D);
// - signed in without a research description yet: onboarding, at /welcome (lane A);
// - otherwise: their front page (components/home, lane B).
import { redirect } from "next/navigation";
import Home from "@/components/home/Home";
import Landing from "@/components/landing/Landing";
import { apiGet } from "@/lib/api";

// One call: /profile answers 401 when signed out, 404 before onboarding (no /me first, so a
// visitor at the booth waits on one API call, not two).
export default async function RootPage({ searchParams }) {
  const profile = await apiGet("/profile");
  if (profile.status === 401) {
    return <Landing />;
  }
  if (profile.status === 404) {
    redirect("/welcome");
  }
  return <Home searchParams={searchParams} />; // it also handles an API that is down
}
