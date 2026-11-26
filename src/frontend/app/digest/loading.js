// Shown at once while /digest waits for the API (in live mode, the first search of the day can
// take ~45 s while the embed service wakes up). Grey bars in the shape of the cards to come.
export default function DigestLoading() {
  return (
    <section aria-busy="true">
      <h1>Today&apos;s papers</h1>
      <p className="note" role="status">Picking today&apos;s papers for you…</p>
      {[1, 2, 3].map((n) => (
        <div key={n} className="card skeleton-card" aria-hidden="true">
          <div className="skeleton short" />
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      ))}
    </section>
  );
}
