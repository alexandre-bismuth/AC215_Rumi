// URL: /topics — browse every topic and follow or unfollow it: research areas, labs and companies,
// and arXiv's categories. Each click is saved at once, and the front page follows.
import { LoadFailed } from "@/components/onboarding/PageStates";
import TopicBrowser from "@/components/onboarding/TopicBrowser";
import { Page, PageTitle } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";

export const metadata = { title: "Topics" };

export default async function TopicsPage() {
  const topics = await apiGet("/topics");
  if (topics.status === 401) {
    signInFirst("/topics");
  }
  if (!topics.data) {
    return <LoadFailed title="Topics" path="/topics" />;
  }
  return (
    <Page narrow>
      <div className="flex flex-col gap-8">
        <PageTitle lead="Follow topics to shape your front page. Your changes count from the next one.">
          Topics
        </PageTitle>
        <TopicBrowser topics={topics.data} catalog />
      </div>
    </Page>
  );
}
