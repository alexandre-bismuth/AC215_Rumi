// A dot after a link's text that pulses while the page the link opens is loading. For links to
// pages that have no loading screen: a paper's page and onboarding, which must be able to answer
// 404 or redirect, and a loading screen would send the page before they know (Next.js streaming).
// "use client": useLinkStatus follows the click in the browser. It must sit inside a <Link>.
"use client";

import { useLinkStatus } from "next/link";

export default function PendingHint() {
  const { pending } = useLinkStatus();
  return <span aria-hidden="true" className={pending ? "pending-hint is-pending" : "pending-hint"} />;
}
