// Shown for any URL that has no page.
import Link from "next/link";

export default function NotFound() {
  return (
    <section>
      <h1>Page not found</h1>
      <Link href="/">Back to Rumi</Link>
    </section>
  );
}
