// One source in a list: its name, what was read ("2 pages"), and Remove, which asks first in place
// ("Remove cv.pdf? Remove / Keep") since the text Rumi read is deleted. A row being read or that
// failed shows that instead, with a way to dismiss a failure.
"use client";

import { useEffect, useRef, useState } from "react";
import { Button, Icon } from "@/components/ui";

export function Spinner() {
  return (
    <span
      aria-hidden="true"
      className="size-4 shrink-0 animate-spin rounded-full border-2 border-edge border-t-ink motion-reduce:animate-none"
    />
  );
}

export default function SourceRow({ title, detail, status = "read", error, onRemove, onDismiss }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const confirm = useRef(null);
  const ask = useRef(null);
  const asked = useRef(false);

  // Focus follows the question: onto "Remove" when it opens, back to the × when it closes.
  useEffect(() => {
    if (confirming) {
      confirm.current?.focus();
    } else if (asked.current) {
      ask.current?.focus();
    }
    asked.current = confirming;
  }, [confirming]);

  async function remove() {
    setBusy(true);
    const removed = await onRemove();
    if (!removed) {
      setBusy(false); // the list stays as it was, and the editor says why
      setConfirming(false);
    }
  }

  return (
    <li className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 rounded-lg border border-line px-4 py-3">
      <div className="flex min-w-0 flex-1 items-center gap-3">
        {status === "reading" ? <Spinner /> : status === "error" ? null : <Icon name="check" size={18} className="shrink-0 text-ink" />}
        <span className="truncate">{title}</span>
        {status === "reading" && <span className="shrink-0 text-meta text-grey">Reading…</span>}
        {status === "read" && detail && <span className="shrink-0 text-meta text-grey">{detail}</span>}
      </div>
      {status === "error" && (
        <div className="flex w-full items-start justify-between gap-3">
          <p role="alert" className="text-meta text-red">{error}</p>
          <Button variant="quiet" className="text-meta" onClick={onDismiss}>Dismiss</Button>
        </div>
      )}
      {status === "read" && onRemove && (confirming ? (
        <div className="flex items-center gap-3">
          <span className="text-meta text-grey">Remove {title}?</span>
          <Button ref={confirm} size="sm" onClick={remove} disabled={busy} className="border-red text-red hover:border-red">
            {busy ? "Removing…" : "Remove"}
          </Button>
          <Button variant="quiet" onClick={() => setConfirming(false)} disabled={busy}>Keep</Button>
        </div>
      ) : (
        <button
          ref={ask}
          type="button"
          aria-label={`Remove ${title}`}
          onClick={() => setConfirming(true)}
          className="grid size-8 shrink-0 place-items-center rounded-md text-grey hover:text-ink"
        >
          <Icon name="close" />
        </button>
      ))}
    </li>
  );
}
