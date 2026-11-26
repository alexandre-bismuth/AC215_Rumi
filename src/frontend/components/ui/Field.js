// A labelled input or text box, with an optional hint and error. The label, hint and error are
// tied to the control (htmlFor, aria-describedby), so screen readers read them with it.
// "use client": useId makes the ids, which only works in a client component.
"use client";

import { useId } from "react";

const CONTROL =
  "w-full rounded-md border border-edge bg-raised px-3 text-body text-ink placeholder:text-grey " +
  "aria-[invalid=true]:border-red";

export default function Field({ label, hint, error, multiline = false, className = "", ...props }) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errorId = error ? `${id}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  const control = multiline ? (
    <textarea id={id} className={`${CONTROL} min-h-28 py-3`} aria-describedby={describedBy} aria-invalid={Boolean(error)} {...props} />
  ) : (
    <input id={id} className={`${CONTROL} h-11`} aria-describedby={describedBy} aria-invalid={Boolean(error)} {...props} />
  );
  return (
    <div className={`flex flex-col gap-1.5 ${className}`}>
      <label htmlFor={id} className="text-body font-semibold text-ink">{label}</label>
      {hint && <p id={hintId} className="text-meta text-grey">{hint}</p>}
      {control}
      {error && <p id={errorId} className="text-meta text-red">{error}</p>}
    </div>
  );
}
