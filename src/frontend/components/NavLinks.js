// The top bar's page links. The current page's link is marked (aria-current) and underlined.
// Each is as tall as the bar, its underline on the bar's edge; the 2 px on top puts the labels on
// the same baseline as the "Rumi" title, the search box and Account.
// Hidden where the user has nothing to browse yet: sign-in and onboarding.
// "use client": usePathname (the current URL) only works in the browser.
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
  { href: "/about", label: "About" }, // the landing page: what Rumi is, with an example front page
  { href: "/", label: "For you" },
  { href: "/topics", label: "Topics" },
  { href: "/saved", label: "Saved" },
];

export function showsNav(pathname) {
  return !(pathname === "/signin" || pathname.startsWith("/welcome"));
}

export default function NavLinks({ className = "" }) {
  const pathname = usePathname();
  if (!showsNav(pathname)) {
    return null;
  }
  return (
    <nav aria-label="Main" className={`flex gap-7 ${className}`}>
      {LINKS.map(({ href, label }) => {
        const current = href === "/" ? pathname === "/" : pathname.startsWith(href);
        return (
          <Link
            key={href}
            href={href}
            aria-current={current ? "page" : undefined}
            className={`flex h-16 items-center border-b-2 pt-[2px] text-body no-underline transition-colors ${
              current ? "border-ink text-ink" : "border-transparent text-grey hover:text-ink"
            }`}
          >
            {label}
          </Link>
        );
      })}
    </nav>
  );
}
