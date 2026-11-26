// The chat's question box. Enter sends, Shift+Enter starts a new line, Escape stops an answer.
// While an answer is being written, Send becomes Stop.
"use client";

import { useId } from "react";
import { focusRing } from "./Chip";

export default function Composer({ value, onChange, onSend, onStop, busy, blocked, left, inputRef }) {
  const id = useId();

  function submit(event) {
    event.preventDefault();
    const text = value.trim();
    if (text && !busy && !blocked) onSend(text);
  }

  function onKeyDown(event) {
    // isComposing: Enter that picks a character in an input method (Japanese, Chinese) isn't a send.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) submit(event);
    if (event.key === "Escape" && busy) onStop();
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-2 border-t border-line px-5 pb-5 pt-4">
      <label htmlFor={id} className="sr-only">
        Ask a question about this paper
      </label>
      <div className="flex items-end gap-2">
        {/* field-sizing-content: the box grows with its text, up to max-h-40. */}
        <textarea
          id={id}
          ref={inputRef}
          rows={2}
          maxLength={2000}
          value={value}
          disabled={blocked}
          placeholder={blocked ? "No questions left today" : "Ask a question"}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={onKeyDown}
          className={`field-sizing-content max-h-40 min-h-11 flex-1 resize-none rounded-md border border-edge bg-ground px-3 py-2.5 text-ink placeholder:text-grey disabled:opacity-60 ${focusRing}`}
        />
        {busy ? (
          <button
            type="button"
            onClick={onStop}
            className={`h-11 shrink-0 rounded-md border border-edge px-4 ${focusRing}`}
          >
            Stop
          </button>
        ) : (
          <button
            type="submit"
            disabled={blocked || !value.trim()}
            className={`h-11 shrink-0 rounded-md bg-blue px-4 font-semibold text-ground disabled:opacity-50 ${focusRing}`}
          >
            Send
          </button>
        )}
      </div>
      <p className="text-meta text-grey">
        Rumi can be wrong. Check claims against the paper.
        {left > 0 && left <= 5 && ` ${left} ${left === 1 ? "question" : "questions"} left today.`}
      </p>
    </form>
  );
}
