// URL: /account/topics — the topics the user follows: stop following one, or find another.
// The whole catalog is at /topics.
import BackLink from "@/components/onboarding/BackLink";
import { LoadFailed } from "@/components/onboarding/PageStates";
import TopicBrowser from "@/components/onboarding/TopicBrowser";
import { Page, PageTitle } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";

export const metadata = { title: "Your topics" };

export default async function AccountTopicsPage() {
  const topics = await apiGet("/topics");
  if (topics.status === 401) {
    signInFirst("/account/topics");
  }
  if (!topics.data) {
    return <LoadFailed title="Your topics" path="/account/topics" />;
  }
  return (
    <Page narrow>
      <div className="flex flex-col gap-8">
        <BackLink />
        <PageTitle lead="Your front page leads with papers on these topics.">Your topics</PageTitle>
        <TopicBrowser topics={topics.data} />
      </div>
    </Page>
  );
}

