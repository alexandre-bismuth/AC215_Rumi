// "More like this" and "Less like this" for one paper: a 👍 or 👎 for the ranking (POST /feedback,
// through the sendFeedback server action). They start with the vote the API has saved, so a reload
// keeps it. "use client": they react to clicks in the browser.
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { sendFeedback } from "@/app/actions";
import { focusRing } from "@/components/chat/Chip";

const CHOICES = [
  ["up", "More like this"],
  ["down", "Less like this"],
];

export default function VoteButtons({ itemId, saved = null }) {
  const [vote, setVote] = useState(saved); // null, "up" or "down"
  const [state, setState] = useState("idle"); // "idle", "sending", "saved" or "failed"
  const pathname = usePathname();
  const router = useRouter();

  async function send(choice) {
    setState("sending");
    const { ok, signIn } = await sendFeedback(itemId, choice);
    if (signIn) {
      router.push(`/signin?next=${encodeURIComponent(pathname)}`); // the sign-in expired
      return;
    }
    if (ok) setVote(choice);
    setState(ok ? "saved" : "failed"); // failed: the API is down; the old vote stays shown
  }

  return (
    <div className="flex items-center gap-5">
      {CHOICES.map(([choice, label]) => (
        <button
          key={choice}
          type="button"
          aria-pressed={vote === choice}
          disabled={state === "sending"}
          onClick={() => send(choice)}
          className={`rounded py-1.5 aria-pressed:font-semibold aria-pressed:text-ink ${vote === choice ? "" : "text-grey hover:text-ink"} ${focusRing}`}
        >
          {label}
        </button>
      ))}
      <span role="status" className={`text-meta ${state === "failed" ? "text-red" : "text-grey"}`}>
        {state === "saved" && "Saved"}
        {state === "failed" && "Not saved, try again"}
      </span>
    </div>
  );
}
