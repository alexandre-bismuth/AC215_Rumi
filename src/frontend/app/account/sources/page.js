// URL: /account/sources — what Rumi reads about the user's work: add or remove documents, accounts,
// notes and pages, and edit the description (components/onboarding/SourcesEditor.js).
import BackLink from "@/components/onboarding/BackLink";
import { LoadFailed } from "@/components/onboarding/PageStates";
import SourcesEditor from "@/components/onboarding/SourcesEditor";
import { Page, PageTitle } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";
import { connectState } from "@/lib/connect";

export const metadata = { title: "Your sources" };

// searchParams: ?connect=…&result=…, when a connection comes back (lib/connect.js).
export default async function AccountSourcesPage({ searchParams }) {
  const [sources, connect] = await Promise.all([apiGet("/sources"), connectState(searchParams)]);
  if (sources.status === 401) {
    signInFirst("/account/sources");
  }
  if (!sources.data) {
    return <LoadFailed title="Your sources" path="/account/sources" />;
  }
  return (
    <Page narrow>
      <div className="flex flex-col gap-8">
        <BackLink />
        <PageTitle lead="Changes count from your next front page.">
          Your sources
        </PageTitle>
        <SourcesEditor initial={sources.data} connect={connect} mode="account" />
      </div>
    </Page>
  );
}
