// Approve and Decline for one waiting request on /admin, or only Approve for a declined one (a
// decline by mistake). The page reloads its list afterwards (app/admin/actions.js revalidates it).
"use client";

import { useState, useTransition } from "react";
import { decide } from "@/app/admin/actions";
import { Button } from "@/components/ui";

export default function DecideButtons({ userId, email, approveOnly = false }) {
  const [error, setError] = useState(null);
  const [pending, startDeciding] = useTransition();

  const choose = (decision) =>
    startDeciding(async () => {
      const result = await decide(userId, decision);
      setError(result.ok ? null : result.gone ? "Already decided: reload the page." : "That didn’t work. Try again.");
    });

  return (
    <div className="flex flex-col items-start gap-2 sm:items-end">
      <div className="flex gap-2">
        <Button size="sm" disabled={pending} onClick={() => choose("approve")} aria-label={`Approve ${email}`}>
          Approve
        </Button>
        {!approveOnly && (
          <Button size="sm" disabled={pending} onClick={() => choose("decline")} aria-label={`Decline ${email}`}>
            Decline
          </Button>
        )}
      </div>
      {error && <p role="alert" className="text-meta text-red">{error}</p>}
    </div>
  );
}
