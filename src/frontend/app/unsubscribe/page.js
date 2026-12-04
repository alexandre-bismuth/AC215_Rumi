// URL: /unsubscribe?token=… — the weekly email's "Unsubscribe" link, with no sign-in. Opening it
// changes nothing (mail scanners open links): the button does, through POST /email/unsubscribe,
// which turns off the email of the reader whose token it is. An unknown token gets the same answer.
// Mail clients' one-click unsubscribe skips this page (one-click/route.js).
import { redirect } from "next/navigation";
import { Button, Notice, Page, PageTitle } from "@/components/ui";
import { apiPost } from "@/lib/api";

export const metadata = { title: "Unsubscribe", robots: { index: false } };

async function unsubscribe(formData) {
  "use server";
  const token = String(formData.get("token") ?? "").slice(0, 100);
  try {
    await apiPost("/email/unsubscribe", { token });
  } catch {
    redirect(`/unsubscribe?${new URLSearchParams({ token, failed: "1" })}`); // the button again
  }
  redirect("/unsubscribe?done=1");
}

export default async function UnsubscribePage({ searchParams }) {
  const { token, done, failed } = await searchParams;
  const account = (
    <Button href="/account#email" variant="secondary">
      Your account
    </Button>
  );
  if (done) {
    return (
      <Page narrow>
        <div className="flex flex-col items-start gap-6 py-16">
          <PageTitle lead="You won’t get the twice-weekly email any more. You can turn it back on in your account.">
            You’re unsubscribed
          </PageTitle>
          {account}
        </div>
      </Page>
    );
  }
  return (
    <Page narrow>
      <div className="flex flex-col items-start gap-6 py-16">
        <PageTitle lead="You’ll stop getting Rumi’s twice-weekly email. Nothing else changes.">
          Unsubscribe from the twice-weekly email
        </PageTitle>
        {failed && (
          <Notice
            tone="error"
            title="Not done: Rumi’s server isn’t answering. Try again in a minute."
          />
        )}
        {typeof token === "string" && token ? (
          <form action={unsubscribe}>
            <input type="hidden" name="token" value={token} />
            <Button type="submit" variant="primary">
              Unsubscribe
            </Button>
          </form>
        ) : (
          <Notice
            title="This link is incomplete. Turn the email off in your account instead."
            action={account}
          />
        )}
      </div>
    </Page>
  );
}
