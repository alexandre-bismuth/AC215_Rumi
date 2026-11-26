// Shown at once while /account waits for the API: the page's shape, in grey.
import { Page, PageTitle, Skeleton } from "@/components/ui";

export default function AccountLoading() {
  return (
    <Page narrow>
      <PageTitle>Account</PageTitle>
      <p role="status" className="sr-only">Loading your account…</p>
      <div className="mt-8 flex flex-col gap-8">
        <Skeleton className="h-5 w-2/3" />
        <Skeleton className="h-16" />
        <Skeleton className="h-64" />
      </div>
    </Page>
  );
}
