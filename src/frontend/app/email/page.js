// URL: /email — the email of Mondays and Fridays, as it will look. The API renders its HTML (GET
// /email/preview, a Jinja template); this page shows it in an <iframe> at an email's width, so the
// email's own styles don't mix with the app's. While the API answers, Next.js shows
// email/loading.js.
import Link from "next/link";
import { timeLabel } from "@/components/account/schedule";
import { Notice, Page, PageTitle } from "@/components/ui";
import { apiGet, apiGetText, signInFirst } from "@/lib/api";

export const metadata = { title: "Twice-weekly email" };

// When the user gets the email, from their account's settings.
function when(preferences, email) {
  const what = "The email, as it would look now: your best picks since your last one.";
  if (!preferences) return what;
  if (!preferences.weekly_email) return `${what} You haven’t turned it on.`;
  const zone = preferences.timezone.replaceAll("_", " ");
  return `${what} Once sending starts, it goes to ${email} on Mondays and Fridays at ${timeLabel(preferences.email_time)} (${zone}).`;
}

export default async function EmailPreviewPage() {
  const [{ status, text: html }, preferences, me] = await Promise.all([apiGetText("/email/preview"), apiGet("/me/preferences"), apiGet("/me")]);
  if (status === 401) {
    signInFirst("/email");
  }

  return (
    <Page narrow>
      <PageTitle lead={when(preferences.data, me.data?.email)}>Twice-weekly email</PageTitle>
      <Link href="/account#email" className="mt-3 inline-block text-body text-ink underline">Change it in your account</Link>
      <div className="mt-8">
        {html ? (
          // sandbox: the email's HTML runs no script and can't reach this page; its links still open
          // in a new tab, outside the sandbox. Shorter than the screen on phones, where it scrolls.
          <iframe
            title="Twice-weekly email"
            srcDoc={html}
            sandbox="allow-popups allow-popups-to-escape-sandbox"
            className="h-[75dvh] w-full max-w-[680px] rounded-md border border-line bg-[#f1f4f9] sm:h-[1100px]"
          />
        ) : (
          <Notice tone="error" title="The preview can’t be loaded: Rumi’s server isn’t answering." action={<a href="/email" className="text-ink underline">Try again</a>} />
        )}
      </div>
    </Page>
  );
}
