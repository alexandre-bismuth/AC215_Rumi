// The account page's weekly-email settings: on or off, the day, the time, and the time zone they
// are in. Saved together by savePreferences (app/account/actions.js).
// "use client": the day and time switch off with the email, and the browser knows its own zone.
"use client";

import { useActionState, useState, useSyncExternalStore } from "react";
import { savePreferences } from "@/app/account/actions";
import { Button, Notice } from "@/components/ui";
import SaveButton from "./SaveButton";
import { DAYS, TIMES, dayLabel, timeLabel } from "./schedule";

const SELECT = "h-11 w-full rounded-md border border-edge bg-raised px-3 text-body text-ink disabled:opacity-60";

// The browser's time zone, known only once the page runs in the browser (null on the server).
const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || null;
const noChange = () => () => {};

export default function PreferencesForm({ saved, zones }) {
  const [state, formAction] = useActionState(savePreferences, null);
  const current = state?.saved ?? saved;
  const [on, setOn] = useState(current.weekly_email);
  const [zone, setZone] = useState(current.timezone);
  const here = useSyncExternalStore(noChange, browserZone, () => null);

  return (
    <form action={formAction} className="flex flex-col gap-5">
      <label className="flex items-start gap-3 text-body text-ink">
        <input type="checkbox" name="weekly_email" checked={on} onChange={(e) => setOn(e.target.checked)} className="mt-1 size-4 accent-ink" />
        <span>
          Send me a weekly email of my best papers
          <span className="block text-meta text-grey">
            Rumi doesn’t send emails yet: your choice is saved, and the first email goes out once sending starts.
          </span>
        </span>
      </label>

      <div className="grid gap-4 sm:grid-cols-2">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="email_day" className="font-semibold">Day</label>
          <select id="email_day" name="email_day" defaultValue={current.email_day} disabled={!on} className={SELECT}>
            {DAYS.map((day) => <option key={day} value={day}>{dayLabel(day)}</option>)}
          </select>
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="email_time" className="font-semibold">Time</label>
          <select id="email_time" name="email_time" defaultValue={current.email_time} disabled={!on} className={SELECT}>
            {TIMES.map((time) => <option key={time} value={time}>{timeLabel(time)}</option>)}
          </select>
        </div>
      </div>

      <div className="flex flex-col gap-1.5">
        <label htmlFor="timezone" className="font-semibold">Time zone</label>
        <select id="timezone" name="timezone" value={zone} onChange={(e) => setZone(e.target.value)} className={SELECT}>
          {[...new Set([zone, ...zones])].sort().map((name) => (
            <option key={name} value={name}>{name.replaceAll("_", " ")}</option>
          ))}
        </select>
        {here && here !== zone && zones.includes(here) && (
          <Button variant="quiet" className="self-start text-meta underline" onClick={() => setZone(here)}>
            Use this device’s time zone: {here.replaceAll("_", " ")}
          </Button>
        )}
      </div>

      {state?.error && <Notice tone="error" title={state.error} />}
      <SaveButton saved={Boolean(state?.saved)} />
    </form>
  );
}
