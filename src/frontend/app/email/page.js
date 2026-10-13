// URL: /email  — Weekly email preview (wireframe screen 4).
// Shell only: the rendered template from GET /email/preview comes in ticket #7.
export default function EmailPreviewPage() {
  return (
    <section>
      <h1>Weekly email preview</h1>
      <p className="note">Sent Mondays at 8:30 in your time zone.</p>
      <p className="placeholder">
        &quot;Must see this week&quot; and &quot;Relevant to you&quot; come in ticket #7.
      </p>
    </section>
  );
}
