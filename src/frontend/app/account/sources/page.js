// URL: /account/sources — what Rumi reads about the user's work: add or remove PDFs, accounts,
// notes and pages, and edit the description (components/onboarding/SourcesEditor.js).
import BackLink from "@/components/onboarding/BackLink";
import { LoadFailed } from "@/components/onboarding/PageStates";
import SourcesEditor from "@/components/onboarding/SourcesEditor";
import { Page, PageTitle } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";

export const metadata = { title: "Your sources" };

export default async function AccountSourcesPage() {
  const sources = await apiGet("/sources");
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
        <PageTitle lead="What Rumi reads to understand your work. Changes count from your next front page.">
          Your sources
        </PageTitle>
        <SourcesEditor initial={sources.data} mode="account" />
      </div>
    </Page>
  );
}
