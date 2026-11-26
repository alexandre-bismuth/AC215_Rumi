// A form's "Save" button: "Saving…" while the form is sent, then "Saved" next to it until the next
// change. Secondary, not blue: the account page has several forms and no single next action.
"use client";

import { useFormStatus } from "react-dom";
import { Button, Icon } from "@/components/ui";

export default function SaveButton({ saved }) {
  const { pending } = useFormStatus();
  return (
    <div className="flex items-center gap-4">
      <Button type="submit" disabled={pending}>{pending ? "Saving…" : "Save"}</Button>
      <p role="status" className="flex items-center gap-1.5 text-meta text-grey">
        {saved && !pending && <><Icon name="check" />Saved</>}
      </p>
    </div>
  );
}
