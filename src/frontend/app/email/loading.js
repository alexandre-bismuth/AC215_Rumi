// Shown at once while /email waits for the API to build the email from this week's papers.
export default function EmailLoading() {
  return (
    <section aria-busy="true">
      <h1>Weekly email preview</h1>
      <p className="note" role="status">Building your email…</p>
      <div className="email skeleton-frame" aria-hidden="true" />
    </section>
  );
}
