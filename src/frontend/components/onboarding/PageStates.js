// The loading and error states of this lane's pages.
import { Button, Notice, Page, PageTitle, Skeleton } from "@/components/ui";

// While a page waits for the API: its title at once, then grey blocks in the shape of what comes.
// `status` is said to screen readers.
export function LoadingPage({ title, status, blocks = ["h-28", "h-40", "h-28"] }) {
  return (
    <Page narrow>
      <div aria-busy="true" className="flex flex-col gap-8">
        <PageTitle>{title}</PageTitle>
        <p role="status" className="sr-only">{status}</p>
        {blocks.map((height, i) => (
          <Skeleton key={i} className={`w-full ${height}`} />
        ))}
      </div>
    </Page>
  );
}

// The API couldn't be reached or failed: say so, and offer to load the page again.
export function LoadFailed({ title, path }) {
  return (
    <Page narrow>
      <div className="flex flex-col gap-8">
        <PageTitle>{title}</PageTitle>
        <Notice
          tone="error"
          title="Rumi's server isn't answering"
          action={<Button href={path} size="sm">Try again</Button>}
        >
          Your work is safe. Try again in a minute.
        </Notice>
      </div>
    </Page>
  );
}
