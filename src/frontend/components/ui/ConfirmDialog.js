// "Are you sure?" for actions that can't be undone (delete my data, remove a source). Built on the
// browser's <dialog>: it traps focus, closes with Escape and returns focus to the opening button.
// "use client": opening and closing happen in the browser.
"use client";

import { useRef } from "react";
import Button from "./Button";

export default function ConfirmDialog({ trigger, title, children, confirmLabel, onConfirm, danger = false }) {
  const dialog = useRef(null);
  return (
    <>
      <Button variant="secondary" onClick={() => dialog.current?.showModal()}>{trigger}</Button>
      <dialog
        ref={dialog}
        aria-labelledby="confirm-title"
        className="m-auto w-[min(32rem,calc(100%-2rem))] rounded-lg border border-edge bg-raised p-6 text-ink backdrop:bg-ground/80"
      >
        <h2 id="confirm-title" className="font-serif text-title font-semibold">{title}</h2>
        <div className="mt-2 text-body text-grey">{children}</div>
        <form method="dialog" className="mt-6 flex justify-end gap-3">
          <Button variant="quiet" size="md" type="submit">Cancel</Button>
          <Button
            variant={danger ? "secondary" : "primary"}
            className={danger ? "border-red text-red hover:border-red" : ""}
            onClick={async () => {
              await onConfirm();
              dialog.current?.close();
            }}
          >
            {confirmLabel}
          </Button>
        </form>
      </dialog>
    </>
  );
}
