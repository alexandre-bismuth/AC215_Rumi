// Top-bar links ("Digest", "Weekly email").
// Hidden on sign-in and onboarding, where the user has no digest yet.
// "use client" makes this run in the browser, because usePathname
// (which tells us the current URL) only works there.
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const PAGES_WITHOUT_LINKS = ["/", "/signin"];

export default function NavLinks() {
  const pathname = usePathname();
  if (PAGES_WITHOUT_LINKS.includes(pathname)) {
    return null;
  }
  return (
    <nav>
      <Link href="/digest">Digest</Link>
      <Link href="/email">Weekly email</Link>
    </nav>
  );
}
