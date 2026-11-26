// The account page's research description: the text Rumi ranks each day's papers against.
// "use client": the form says "Saving…", then "Saved" or what went wrong, without a reload.
"use client";

import Link from "next/link";
import { useActionState } from "react";
import { saveDescription } from "@/app/account/actions";
import { Field, Notice } from "@/components/ui";
import SaveButton from "./SaveButton";

export default function DescriptionForm({ interests }) {
  // After a failed save, the text box keeps what was typed rather than what was saved before.
  const [state, formAction] = useActionState(saveDescription, null);
  return (
    <form action={formAction} className="flex flex-col gap-4">
      <Field
        multiline
        label="What you work on"
        hint="A few sentences on your research. Rumi ranks each day’s papers against it."
        name="interests"
        rows={6}
        maxLength={2000}
        defaultValue={state?.interests ?? interests}
        placeholder="e.g. I work on contrastive learning for scientific document retrieval, mostly embedding models and evaluation on small labelled datasets."
      />
      {state?.error && (
        <Notice tone="error" title={state.error}>
          {state.signIn && <Link href="/signin?next=/account">Sign in again</Link>}
        </Notice>
      )}
      <SaveButton saved={Boolean(state?.saved)} />
    </form>
  );
}
