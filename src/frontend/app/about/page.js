// URL: /about — the landing page for everyone, signed in or not (at /, only signed-out visitors
// see it). Public.
import Landing from "@/components/landing/Landing";

export const metadata = {
  title: "About",
  description: "Today’s hottest signals, picked for your research. See a front page Rumi made from the example day.",
};

export default function AboutPage() {
  return <Landing />;
}
