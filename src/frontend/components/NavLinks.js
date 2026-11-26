// The top bar's page links. The current page's link is marked (aria-current) and underlined.
// Hidden where the user has nothing to browse yet: sign-in and onboarding.
// "use client": usePathname (the current URL) only works in the browser.
"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const LINKS = [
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
            className={`border-b-2 py-5 text-body no-underline transition-colors ${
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
