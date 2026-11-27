// URL: /welcome — onboarding, step 1: what the user works on. Everything is optional: documents,
// accounts, notes, any page, and a description in their own words (components/onboarding). Above
// them, the request for the Gemini features, invite-only (components/gemini).
import { GeminiCard } from "@/components/gemini/GeminiAccess";
import { LoadFailed } from "@/components/onboarding/PageStates";
import SourcesEditor from "@/components/onboarding/SourcesEditor";
import StepHeader from "@/components/onboarding/StepHeader";
import { Page, PageTitle } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";
import { connectState } from "@/lib/connect";

export const metadata = { title: "Welcome" };

const TITLE = "Show Rumi what you work on";

// searchParams: ?connect=…&result=…, when a connection comes back (lib/connect.js).
export default async function WelcomePage({ searchParams }) {
  const [sources, gemini, connect] = await Promise.all([
    apiGet("/sources"),
    apiGet("/gemini"),
    connectState(searchParams),
  ]);
  if (sources.status === 401) {
    signInFirst("/welcome");
  }
  if (!sources.data) {
    return <LoadFailed title={TITLE} path="/welcome" />;
  }
  return (
    <Page narrow>
      <div className="flex flex-col gap-8">
        <StepHeader step={1} link={{ href: "/welcome/topics", label: "Skip for now" }} />
        <PageTitle lead="Everything here is optional. The more Rumi sees, the better your first front page. You can change any of it later.">
          {TITLE}
        </PageTitle>
        {gemini.data && <GeminiCard initial={gemini.data} />}
        <SourcesEditor initial={sources.data} connect={connect} mode="welcome" />
      </div>
    </Page>
  );
}
