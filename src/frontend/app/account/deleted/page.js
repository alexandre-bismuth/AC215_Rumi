// URL: /account/deleted — where "Delete my data" ends (components/account/DeleteData.js). The
// session is already over, so the page needs no sign-in and calls no API.
import { Button, Page, PageTitle } from "@/components/ui";

export const metadata = { title: "Your data is deleted", robots: { index: false } };

export default function DeletedPage() {
  return (
    <Page narrow>
      <div className="flex flex-col items-start gap-6 py-16">
        <PageTitle lead="Rumi no longer keeps anything about you, and you’re signed out.">Your data is deleted</PageTitle>
        <Button href="/" variant="primary">Back to Rumi</Button>
      </div>
    </Page>
  );
}
