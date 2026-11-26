// Save a paper for later (Saved, /saved), or remove it. It shows the new state at once and goes
// back if the API refuses. `compact`: an icon only, for the grid and lists; otherwise a button
// with its word, for the lead story. While the API answers it is busy (aria-busy) rather than
// disabled: a disabled button loses the keyboard's focus. "use client": it reacts to clicks.
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { setSaved } from "@/app/home/actions";
import { Icon, buttonClasses } from "@/components/ui";

export default function SaveButton({ itemId, saved: initial, compact = false }) {
  const [saved, setState] = useState(initial);
  const [failed, setFailed] = useState(false);
  const [pending, startTransition] = useTransition();
  const pathname = usePathname();
  const router = useRouter();

  function toggle() {
    if (pending) return;
    const next = !saved;
    setState(next);
    setFailed(false);
    startTransition(async () => {
      const { ok, signIn } = await setSaved(itemId, next).catch(() => ({ ok: false })); // e.g. offline
      if (signIn) {
        router.push(`/signin?next=${encodeURIComponent(pathname)}`); // the sign-in expired
      } else if (!ok) {
        setState(!next); // the API is down: show what is really saved
        setFailed(true);
      }
    });
  }

  const icon = <Icon name="bookmark" className={saved ? "fill-current" : ""} />;
  return (
    <span className="inline-flex items-center gap-2">
      {compact ? (
        <button
          type="button"
          aria-label="Save"
          aria-pressed={saved}
          aria-busy={pending}
          onClick={toggle}
          className={`grid size-9 place-items-center rounded-md transition-colors aria-busy:cursor-wait ${saved ? "text-ink" : "text-grey hover:text-ink"}`}
        >
          {icon}
        </button>
      ) : (
        <button
          type="button"
          aria-pressed={saved}
          aria-busy={pending}
          onClick={toggle}
          className={buttonClasses({ variant: "secondary", className: "aria-busy:cursor-wait" })}
        >
          {icon}
          {saved ? "Saved" : "Save"}
        </button>
      )}
      <span role="status" className="text-meta text-red">{failed && "Not saved, try again"}</span>
    </span>
  );
}
