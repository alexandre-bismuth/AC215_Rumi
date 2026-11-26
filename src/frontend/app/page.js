// URL: / — what a visitor sees here depends on who they are:
// - signed out (the live site needs a sign-in): the landing page (components/landing, lane D);
// - signed in without a research description yet: onboarding, at /welcome (lane A);
// - otherwise: their front page (components/home, lane B).
import { redirect } from "next/navigation";
import Home from "@/components/home/Home";
import Landing from "@/components/landing/Landing";
import { apiGet } from "@/lib/api";

export default async function RootPage({ searchParams }) {
  const me = await apiGet("/me");
  if (me.status === 401) {
    return <Landing />;
  }
  const profile = await apiGet("/profile");
  if (profile.status === 404) {
    redirect("/welcome");
  }
  return <Home searchParams={searchParams} />; // it also handles an API that is down
}
