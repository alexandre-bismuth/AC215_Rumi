// The chat's question box. Enter sends, Shift+Enter starts a new line, Escape stops an answer.
// While an answer is being written, Send becomes Stop. `blocked`: why no question can be asked
// ("No questions left today"), or null.
"use client";

import { useId } from "react";
import { Button } from "@/components/ui";

export default function Composer({ value, onChange, onSend, onStop, busy, blocked, left, inputRef, kind = "paper" }) {
  const id = useId();

  function submit(event) {
    event.preventDefault();
    const text = value.trim();
    if (text && !busy && !blocked) onSend(text);
  }

  function onKeyDown(event) {
    // isComposing: an Enter that picks a character in an input method (Japanese, Chinese) isn't a send.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) submit(event);
    if (event.key === "Escape" && busy) onStop();
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-2 border-t border-line px-5 pb-5 pt-4">
      <label htmlFor={id} className="sr-only">
        Ask a question about this {kind}
      </label>
      <div className="flex items-end gap-2">
        {/* field-sizing-content: the box grows with its text, up to max-h-40. */}
        <textarea
          id={id}
          ref={inputRef}
          rows={2}
          maxLength={2000}
          value={value}
          disabled={Boolean(blocked)}
          placeholder={blocked ?? "Ask a question"}
          onChange={(event) => onChange(event.target.value)}
          onKeyDown={onKeyDown}
          className="field-sizing-content max-h-40 min-h-11 flex-1 resize-none rounded-md border border-edge bg-ground px-3 py-2.5 text-ink placeholder:text-grey disabled:opacity-60"
        />
        {busy ? (
          <Button onClick={onStop} className="shrink-0">Stop</Button>
        ) : (
          <Button type="submit" variant="primary" disabled={Boolean(blocked) || !value.trim()} className="shrink-0">
            Send
          </Button>
        )}
      </div>
      <p className="text-meta text-grey">
        Rumi can be wrong. Check claims against the {kind}.
        {left > 0 && left <= 5 && ` ${left} ${left === 1 ? "question" : "questions"} left today.`}
      </p>
    </form>
  );
}
