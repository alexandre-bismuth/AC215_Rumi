// 👍/👎 for one paper. Clicking calls the sendFeedback server action (POST /feedback),
// then shows which vote was saved. "use client": it reacts to clicks in the browser.
"use client";

import { useState } from "react";
import { sendFeedback } from "@/app/actions";

export default function FeedbackButtons({ itemId, label }) {
  const [vote, setVote] = useState(null); // null, "up" or "down": the saved vote
  const [failed, setFailed] = useState(false);

  async function send(choice) {
    try {
      await sendFeedback(itemId, choice);
      setVote(choice);
      setFailed(false);
    } catch {
      setFailed(true); // the API is down: let the user try again
    }
  }

  return (
    <div className="feedback">
      {label && <span className="note">{label}</span>}
      <button type="button" aria-label="Good suggestion" aria-pressed={vote === "up"} onClick={() => send("up")}>👍</button>
      <button type="button" aria-label="Bad suggestion" aria-pressed={vote === "down"} onClick={() => send("down")}>👎</button>
      {vote && <span className="note">Thanks</span>}
      {failed && <span className="note error">Not saved, try again</span>}
    </div>
  );
}
