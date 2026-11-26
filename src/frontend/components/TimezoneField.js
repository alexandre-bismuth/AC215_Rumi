// A hidden form field holding the browser's time zone (e.g. "America/New_York"), so the
// weekly email can go out on Monday at 8:30 local time without asking the user.
// "use client": the time zone is only known in the browser.
"use client";

import { useSyncExternalStore } from "react";

// The zone doesn't change while the page is open: nothing to subscribe to.
const subscribe = () => () => {};
// Some browsers don't say (undefined): keep UTC. A zone the API doesn't know is saveProfile's job.
const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

export default function TimezoneField() {
  // UTC while the server renders the page, the browser's zone once it runs in the browser. React
  // keeps the value, so resetting the form after a failed save doesn't put UTC back.
  const zone = useSyncExternalStore(subscribe, browserZone, () => "UTC");
  return <input type="hidden" name="timezone" value={zone} />;
}
