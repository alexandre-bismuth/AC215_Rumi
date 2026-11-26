// The onboarding form: research description, weekly-email choice and, hidden, the browser's time
// zone. It calls the saveProfile server action, which opens the digest once the profile is saved.
// "use client": the form shows "Saving…" while it waits, and the action's error without reloading.
"use client";

import Link from "next/link";
import { useActionState } from "react";
import { useFormStatus } from "react-dom";
import { saveProfile } from "@/app/actions";
import TimezoneField from "@/components/TimezoneField";

// Disabled while the form is being saved, so a second click doesn't send it twice.
function SubmitButton() {
  const { pending } = useFormStatus();
  return (
    <button type="submit" className="button" disabled={pending}>
      {pending ? "Saving…" : "Build my digest →"}
    </button>
  );
}

export default function OnboardingForm({ saved, email }) {
  // state: null, or what saveProfile returned when saving failed (the message and what was typed).
  const [state, formAction] = useActionState(saveProfile, null);
  // After a failed save, the form keeps what the user typed rather than what was saved before.
  const interests = state?.interests ?? saved?.interests ?? "";
  const weeklyEmail = state?.weekly_email ?? saved?.weekly_email ?? true;

  return (
    <>
      {state?.error && (
        <p className="placeholder error" role="alert">
          {state.error} {state.signIn && <Link href="/signin?next=/">Sign in again</Link>}
        </p>
      )}
      <form action={formAction} className="form">
        <label htmlFor="interests">Research focus &amp; methodology</label>
        <textarea
          id="interests"
          name="interests"
          rows={6}
          required
          maxLength={2000}
          defaultValue={interests}
          placeholder="e.g. I work on contrastive learning for scientific document retrieval, mostly embedding models and evaluation on small labelled datasets."
        />

        <label className="checkbox">
          <input type="checkbox" name="weekly_email" defaultChecked={weeklyEmail} />
          Send me a weekly email of my top papers
        </label>
        <p className="note">
          Mondays at 8:30 your time{email ? `, to ${email}` : ""}, once sending starts.
        </p>

        <TimezoneField />
        <SubmitButton />
      </form>
    </>
  );
}
