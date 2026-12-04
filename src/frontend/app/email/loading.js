// Shown at once while /email waits for the API to build the email from the papers since the last.
import { Page, PageTitle, Skeleton } from "@/components/ui";

export default function EmailLoading() {
  return (
    <Page narrow>
      <PageTitle lead="Building your email…">Twice-weekly email</PageTitle>
      <p role="status" className="sr-only">Building your email…</p>
      <Skeleton className="mt-8 h-[480px] w-full max-w-[680px]" />
    </Page>
  );
}
