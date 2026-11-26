// "More like this" and "Less like this": the 👍 and 👎 of POST /feedback, which train the ranking.
// They start with the vote the API has kept (`vote`). The pressed one, clicked again, takes the
// vote back. While the API answers they are busy (aria-busy) rather than disabled, which would
// lose the keyboard's focus. "use client": it reacts to clicks.
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { sendFeedback } from "@/app/actions";

const CHOICES = [
  ["up", "More like this"],
  ["down", "Less like this"],
];

export default function MoreLess({ itemId, vote: initial }) {
  const [vote, setVote] = useState(initial);
  const [failed, setFailed] = useState(false);
  const [pending, startTransition] = useTransition();
  const pathname = usePathname();
  const router = useRouter();

  function send(choice) {
    if (pending) return;
    const before = vote;
    const next = vote === choice ? null : choice;
    setVote(next);
    setFailed(false);
    startTransition(async () => {
      // A failed call (no connection to this site) is a vote not saved, never a broken page.
      const { ok, signIn } = await sendFeedback(itemId, next).catch(() => ({ ok: false }));
      if (signIn) {
        router.push(`/signin?next=${encodeURIComponent(pathname)}`); // the sign-in expired
      } else if (!ok) {
        setVote(before); // the API is down: the kept vote stays shown
        setFailed(true);
      }
    });
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-x-5 gap-y-1 text-meta">
      {CHOICES.map(([choice, label]) => (
        <button
          key={choice}
          type="button"
          aria-pressed={vote === choice}
          aria-busy={pending}
          onClick={() => send(choice)}
          className={`py-1.5 transition-colors aria-busy:cursor-wait ${
            vote === choice ? "font-semibold text-ink underline underline-offset-4" : "text-grey hover:text-ink"
          }`}
        >
          {label}
        </button>
      ))}
      <span role="status" className="text-red">{failed && "Not saved, try again"}</span>
    </span>
  );
}
