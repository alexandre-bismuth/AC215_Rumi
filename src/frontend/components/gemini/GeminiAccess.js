// The Gemini features' state for the signed-in user, and the button that asks for them. Gemini is
// invite-only during the beta and free for the user (src/api/invites.py). The same block is on
// /welcome (in GeminiCard), /account, and a paper's page, where it takes the chat's place.
// `initial`: GET /gemini's { state, credit, left }. `primary`: the blue button, where it is the
// page's one next action (not on /welcome, whose next action is Continue).
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { requestGemini } from "@/app/actions";
import { Button } from "@/components/ui";
import { dollars } from "@/lib/format";

// What each state says. "on" and "used_up" name the credit. `available` is false where this copy
// of Rumi has no Gemini key (a fresh clone): nothing to ask for there.
function message({ state, credit, left, available }) {
  if (available === false) {
    return "This copy of Rumi has no Gemini key, so the Gemini features are off.";
  }
  switch (state) {
    case "requested":
      return "You asked for the Gemini features: we approve each request by hand. Until then, Rumi works without them: paper titles instead of headlines, and no chat.";
    case "on":
      return `Gemini features are on: ${dollars(left)} of your ${dollars(credit)} left. Rumi pays for it.`;
    case "used_up":
      return `You’ve used your ${dollars(credit)} of Gemini credit, so the Gemini features are off. Everything else works as before.`;
    case "declined":
      return "Your request for the Gemini features wasn’t approved. Everything else works as before.";
    default:
      return "Gemini writes a headline and a one-line summary for each paper, suggests topics from your work, and answers your questions about any paper. It’s free for you: Rumi pays for it.";
  }
}

export default function GeminiAccess({ initial, primary = true, intro }) {
  const [access, setAccess] = useState(initial);
  const [failed, setFailed] = useState(false);
  const [sending, startSending] = useTransition();
  const router = useRouter();
  const pathname = usePathname();

  const ask = () =>
    startSending(async () => {
      const result = await requestGemini();
      if (result?.signIn) {
        router.push(`/signin?next=${encodeURIComponent(pathname)}`);
        return;
      }
      setFailed(!result);
      if (result) setAccess(result);
    });

  return (
    <div className="flex flex-col items-start gap-3">
      {intro && <p className="text-body text-ink">{intro}</p>}
      <p role="status" className="max-w-prose text-body text-grey">{message(access)}</p>
      {access.state === "none" && access.available !== false && (
        <Button variant={primary ? "primary" : "secondary"} onClick={ask} disabled={sending}>
          {sending ? "Sending…" : "Enable Gemini features"}
        </Button>
      )}
      {failed && <p role="alert" className="text-body text-red">Your request couldn’t be sent. Try again.</p>}
    </div>
  );
}

// The block as a card of its own, with its title: on /welcome, above the sources.
export function GeminiCard({ initial }) {
  return (
    <section aria-labelledby="gemini-title" className="flex flex-col gap-3 rounded-lg border border-edge bg-raised p-5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h2 id="gemini-title" className="text-title font-semibold text-ink">Gemini features</h2>
        <span className="rounded-full border border-edge px-2.5 py-0.5 text-meta text-grey">Invite only</span>
      </div>
      <GeminiAccess initial={initial} primary={false} />
    </section>
  );
}
