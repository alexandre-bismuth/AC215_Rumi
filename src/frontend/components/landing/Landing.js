// What a signed-out visitor sees at / (app/page.js). A stand-in until lane D's landing page
// replaces this file.
import { Button, Page, PageTitle } from "@/components/ui";

export default function Landing() {
  return (
    <Page narrow>
      <div className="flex flex-col items-start gap-6 py-16">
        <PageTitle lead="Describe your research once. Each morning, Rumi picks the few new arXiv papers closest to it.">
          Today’s arXiv papers, picked for your research.
        </PageTitle>
        <Button href="/signin" variant="primary">Build my digest</Button>
      </div>
    </Page>
  );
}
