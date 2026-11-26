// A grey block shaped like content that is still loading, so the page doesn't jump when it
// arrives. Purely visual: the page's loading.js says "Loading…" for screen readers.
export default function Skeleton({ className = "" }) {
  return <div aria-hidden="true" className={`animate-pulse rounded-md bg-raised motion-reduce:animate-none ${className}`} />;
}
