// A hidden form field holding the browser's time zone (e.g. "America/New_York"), so the
// weekly email can go out on Monday at 8:30 local time without asking the user.
// "use client": the time zone is only known in the browser.
"use client";

import { useEffect, useRef } from "react";

export default function TimezoneField() {
  const field = useRef(null); // the <input> element below
  useEffect(() => {
    // Runs once in the browser, after the page appears: fill in the real time zone.
    field.current.value = Intl.DateTimeFormat().resolvedOptions().timeZone;
  }, []);
  return <input ref={field} type="hidden" name="timezone" defaultValue="UTC" />;
}
