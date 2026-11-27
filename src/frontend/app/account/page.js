// URL: /account — the signed-in user's account: who they are, links to what Rumi knows of their
// research (/account/sources and /account/topics edit it), the Gemini features (invite-only; for
// an admin, the requests waiting at /admin), the weekly email and time zone, sign out, and
// deleting their data.
import Link from "next/link";
import DeleteData from "@/components/account/DeleteData";
import PreferencesForm from "@/components/account/PreferencesForm";
import SignOutButton from "@/components/account/SignOutButton";
import GeminiAccess from "@/components/gemini/GeminiAccess";
import { Notice, Page, PageTitle } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";

export const metadata = { title: "Account" };

const PROVIDERS = { "google.com": "Google", "github.com": "GitHub" };

// The time zones the browser and the API both know (IANA names, e.g. "America/New_York"); read on
// the server, so the list doesn't depend on the visitor's browser.
const ZONES = [...new Set(["UTC", ...Intl.supportedValuesOf("timeZone")])];

// One part of the page: its title on the left (above, on a phone), its content on the right.
function Section({ id, title, children }) {
  return (
    <section aria-labelledby={id} className="grid gap-4 border-t border-line py-8 md:grid-cols-[200px_minmax(0,1fr)] md:gap-10">
      <h2 id={id} className="text-title font-semibold text-ink">{title}</h2>
      <div className="flex min-w-0 flex-col gap-4">{children}</div>
    </section>
  );
}

export default async function AccountPage() {
  const [me, preferences, gemini] = await Promise.all([apiGet("/me"), apiGet("/me/preferences"), apiGet("/gemini")]);
  if ([me.status, preferences.status].includes(401)) {
    signInFirst("/account");
  }
  if (!me.data || !preferences.data) {
    return (
      <Page narrow>
        <PageTitle>Account</PageTitle>
        <div className="mt-8">
          <Notice tone="error" title="Your account can’t be loaded: Rumi’s server isn’t answering." action={<a href="/account" className="text-ink underline">Try again</a>} />
        </div>
      </Page>
    );
  }

  const apiKey = process.env.FIREBASE_API_KEY; // sign-in is off without it (make app)
  const provider = PROVIDERS[me.data.provider];
  const who = provider ? `Signed in as ${me.data.email} with ${provider}.` : `Signed in as ${me.data.email}.`;
  return (
    <Page narrow>
      <PageTitle lead={apiKey ? who : `${who} Sign-in is off on this copy of Rumi: everyone is the development user.`}>
        Account
      </PageTitle>

      <div className="mt-8">
        <Section id="research" title="Your research">
          <p className="text-body text-grey">What Rumi ranks each day’s papers against.</p>
          <ul className="flex flex-wrap gap-x-6 gap-y-2 text-body">
            <li><Link href="/account/sources" className="text-ink underline">Your description and sources</Link></li>
            <li><Link href="/account/topics" className="text-ink underline">Your topics</Link></li>
          </ul>
        </Section>

        {gemini.data && (
          <Section id="gemini" title="Gemini features">
            <GeminiAccess initial={gemini.data} />
            {gemini.data.admin && (
              <Link href="/admin" className="self-start text-body text-ink underline">
                Gemini requests: {gemini.data.pending} waiting
              </Link>
            )}
          </Section>
        )}

        <Section id="email" title="Weekly email">
          <PreferencesForm saved={preferences.data} zones={ZONES} />
          <Link href="/email" className="self-start text-body text-ink underline">Preview the email</Link>
        </Section>

        {apiKey && (
          <Section id="sign-out" title="Sign out">
            <p className="text-body text-grey">Sign out of Rumi in this browser.</p>
            <div><SignOutButton apiKey={apiKey} /></div>
          </Section>
        )}

        <Section id="delete" title="Delete my data">
          <p className="text-body text-grey">
            Delete your account and everything Rumi keeps about you. <Link href="/privacy" className="text-ink underline">What Rumi keeps</Link>
          </p>
          <DeleteData apiKey={apiKey} providerName={provider} />
        </Section>
      </div>
    </Page>
  );
}
