// URL: /admin — for admins only (Firebase uids in the API's ADMIN_UIDS): the requests for the
// Gemini features, waiting ones first, with Approve and Decline; then who has them and what each
// has spent, against the credit we gave. Anyone else gets the not-found page.
import { notFound } from "next/navigation";
import DecideButtons from "@/components/gemini/DecideButtons";
import { Notice, Page, PageTitle } from "@/components/ui";
import { apiGet, signInFirst } from "@/lib/api";
import { dollars } from "@/lib/format";

export const metadata = { title: "Gemini requests", robots: { index: false } };

const PROVIDERS = { "google.com": "Google", "github.com": "GitHub" };
// "26 Nov, 14:05", in UTC: the server's time zone isn't the admin's.
const WHEN = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "UTC" });

// One person: email, how they signed in (a GitHub email isn't verified), uid, then `children`.
function Row({ request, children }) {
  // No provider: the development user, where sign-in is optional.
  const how = request.provider ? `With ${PROVIDERS[request.provider] ?? request.provider}` : "Without sign-in";
  return (
    <li className="flex flex-col gap-3 border-t border-line py-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex min-w-0 flex-col gap-0.5">
        <p className="break-words text-body text-ink">{request.email}</p>
        <p className="break-all text-meta text-grey">
          {how}, asked {WHEN.format(new Date(request.requested_at))} UTC. Account {request.user_id}
        </p>
      </div>
      {children}
    </li>
  );
}

function Part({ id, title, children }) {
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2">
      <h2 id={id} className="text-title font-semibold text-ink">{title}</h2>
      {children}
    </section>
  );
}

export default async function AdminPage() {
  const { status, data } = await apiGet("/admin/gemini");
  if (status === 401) {
    signInFirst("/admin");
  }
  if (status === 403) {
    notFound(); // not an admin: as if the page didn't exist
  }
  if (!data) {
    return (
      <Page narrow>
        <PageTitle>Gemini requests</PageTitle>
        <div className="mt-8">
          <Notice tone="error" title="The requests can’t be loaded: Rumi’s server isn’t answering." action={<a href="/admin" className="text-ink underline">Try again</a>} />
        </div>
      </Page>
    );
  }

  const waiting = data.filter((r) => r.status === "requested");
  const approved = data.filter((r) => r.status === "approved");
  const declined = data.filter((r) => r.status === "declined");
  const spent = approved.reduce((sum, r) => sum + r.spent, 0);
  const granted = approved.reduce((sum, r) => sum + r.credit, 0);
  return (
    <Page narrow>
      <PageTitle lead={`Approving gives a person Gemini credit, paid by us. So far ${dollars(spent)} spent of ${dollars(granted)} given, by ${approved.length} ${approved.length === 1 ? "person" : "people"}.`}>
        Gemini requests
      </PageTitle>

      <div className="mt-8 flex flex-col gap-10">
        <Part id="waiting" title={`Waiting (${waiting.length})`}>
          {waiting.length === 0 ? (
            <p className="text-body text-grey">No requests waiting.</p>
          ) : (
            <ul className="border-b border-line">
              {waiting.map((r) => (
                <Row key={r.user_id} request={r}>
                  <DecideButtons userId={r.user_id} email={r.email} />
                </Row>
              ))}
            </ul>
          )}
        </Part>

        {approved.length > 0 && (
          <Part id="approved" title={`Approved (${approved.length})`}>
            <ul className="border-b border-line">
              {approved.map((r) => (
                <Row key={r.user_id} request={r}>
                  <p className="shrink-0 text-body text-grey">{dollars(r.spent)} of {dollars(r.credit)} spent</p>
                </Row>
              ))}
            </ul>
          </Part>
        )}

        {declined.length > 0 && (
          <Part id="declined" title={`Declined (${declined.length})`}>
            <ul className="border-b border-line">
              {declined.map((r) => (
                <Row key={r.user_id} request={r}>
                  <DecideButtons userId={r.user_id} email={r.email} approveOnly />
                </Row>
              ))}
            </ul>
          </Part>
        )}
      </div>
    </Page>
  );
}
