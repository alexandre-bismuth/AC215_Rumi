// URL: /email  — Weekly email preview (wireframe screen 4, ticket #7).
// The API renders the email's HTML (GET /email/preview, a Jinja template); this page shows it
// in an <iframe> at an email's width, so the email's own styles don't mix with the app's.
// While the API answers, Next.js shows email/loading.js.
import { apiGetText, signInFirst } from "@/lib/api";

export default async function EmailPreviewPage() {
  const { status, text: html } = await apiGetText("/email/preview");
  if (status === 401) {
    signInFirst("/email");
  }

  return (
    <section>
      <h1>Weekly email preview</h1>
      <p className="note">
        Once sending starts, everyone who opted in gets this email on Mondays at 8:30 their time.
        This is exactly what it will contain.
      </p>
      {html ? (
        <iframe className="email" title="Weekly email" srcDoc={html} />
      ) : (
        <p className="placeholder error">
          The preview can&apos;t be loaded: Rumi&apos;s server isn&apos;t answering.{" "}
          <a href="/email">Try again</a> in a minute.
        </p>
      )}
    </section>
  );
}
