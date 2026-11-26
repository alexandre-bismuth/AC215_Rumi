// 👍/👎 for one paper. Clicking calls the sendFeedback server action (POST /feedback). The
// buttons start with the vote the API has saved (`saved`), so a reload keeps it.
// "use client": it reacts to clicks in the browser.
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import { sendFeedback } from "@/app/actions";

export default function FeedbackButtons({ itemId, saved = null, label }) {
  const [vote, setVote] = useState(saved); // null, "up" or "down": the saved vote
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
    if (ok) {
      setVote(choice);
    }
    setState(ok ? "saved" : "failed"); // failed: the API is down; the old vote stays shown
  }

  const sending = state === "sending";
  return (
    <div className="feedback">
      {label && <span className="note">{label}</span>}
      <button type="button" aria-label="Good suggestion" aria-pressed={vote === "up"} disabled={sending} onClick={() => send("up")}>👍</button>
      <button type="button" aria-label="Bad suggestion" aria-pressed={vote === "down"} disabled={sending} onClick={() => send("down")}>👎</button>
      <span className={state === "failed" ? "note error" : "note"} role="status">
        {state === "saved" && "Saved"}
        {state === "failed" && "Not saved, try again"}
      </span>
    </div>
  );
}
