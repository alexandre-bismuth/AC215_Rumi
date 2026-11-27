// Shown for any URL that has no page, and for a paper that doesn't exist (status 404).
import { Button, Page, PageTitle } from "@/components/ui";

export const metadata = { title: "Page not found" };

export default function NotFound() {
  return (
    <Page narrow>
      <div className="flex flex-col items-start gap-6 py-16">
        <PageTitle lead="This address doesn’t lead to anything on Rumi. The link may be old, or mistyped.">
          Page not found
        </PageTitle>
        <Button href="/" variant="primary">Back to Rumi</Button>
      </div>
    </Page>
  );
}
