// URL: /welcome/topics — onboarding, step 2: pick topics to follow, then "Build my front page".
// The API suggests topics from the user's work (with Gemini, or by keywords without it), so this
// page can take a few seconds the first time: loading.js shows meanwhile.
import { LoadFailed } from "@/components/onboarding/PageStates";
import StepHeader from "@/components/onboarding/StepHeader";
import TopicPicker from "@/components/onboarding/TopicPicker";
import { Page, PageTitle } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";

export const metadata = { title: "Pick your topics" };

const TITLE = "Pick what to follow";

// "cv.pdf, your GitHub repositories and your description"
function listed(parts) {
  return parts.length < 2 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
}

export default async function WelcomeTopicsPage() {
  const picks = await apiGet("/topics/picks");
  if (picks.status === 401) {
    signInFirst("/welcome/topics");
  }
  if (!picks.data) {
    return <LoadFailed title={TITLE} path="/welcome/topics" />;
  }
  const basedOn = picks.data.based_on;
  const lead = basedOn.length
    ? `Suggested from ${listed(basedOn)}. Select as many as you like, and add anything else below.`
    : "Select as many as you like, and add anything else below.";
  return (
    <Page narrow>
      <div className="flex flex-col gap-8">
        <StepHeader step={2} link={{ href: "/welcome", label: "Back" }} />
        <PageTitle lead={lead}>{TITLE}</PageTitle>
        <TopicPicker picks={picks.data} />
      </div>
    </Page>
  );
}
