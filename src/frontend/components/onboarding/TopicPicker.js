// Step 2 of onboarding: pick topics to follow, from the sections the API made (suggested from the
// user's work, hottest, labs and companies, nearby) or by searching, then build the front page.
// No topic shows twice: the API keeps the sections apart, and a topic added by search shows once,
// under the search.
// "use client": selecting happens in the browser; only "Build my front page" saves.
"use client";

import { useRouter } from "next/navigation";
import { useState, useTransition } from "react";
import { followOnly, savePreferences } from "@/app/welcome/actions";
import { Button, Notice } from "@/components/ui";
import TopicChip from "./TopicChip";
import TopicSearch from "./TopicSearch";

function Section({ id, title, note, topics, selected, toggle }) {
  if (!topics.length) {
    return null;
  }
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <div>
        <h2 id={id} className="text-title font-semibold">{title}</h2>
        {note && <p className="mt-0.5 text-meta text-grey">{note}</p>}
      </div>
      <div className="flex flex-wrap gap-2">
        {topics.map((topic) => (
          <TopicChip key={topic.id} topic={topic} pressed={selected.has(topic.id)} onClick={() => toggle(topic)} />
        ))}
      </div>
    </section>
  );
}

export default function TopicPicker({ picks }) {
  const [selected, setSelected] = useState(() => new Set(picks.selected));
  // Topics added by search, and followed topics no section shows: listed under the search.
  const [extra, setExtra] = useState(picks.others);
  const [error, setError] = useState(null);
  const [weeklyEmail, setWeeklyEmail] = useState(false);
  const [building, startBuilding] = useTransition();
  const router = useRouter();

  const inSections = new Set(["from_work", "hottest", "labs", "nearby"].flatMap((key) => picks[key].map((t) => t.id)));

  function toggle(topic) {
    setSelected((now) => {
      const next = new Set(now);
      if (next.has(topic.id)) {
        next.delete(topic.id);
      } else {
        next.add(topic.id);
      }
      return next;
    });
  }

  function pickFromSearch(topic) {
    if (!inSections.has(topic.id) && !extra.some((t) => t.id === topic.id)) {
      setExtra((list) => [...list, topic]);
    }
    toggle(topic);
  }

  function build() {
    setError(null);
    startBuilding(async () => {
      const result = await followOnly([...selected]);
      if (result.error) {
        setError(result.error);
        return;
      }
      // The time zone, for the weekly email's hour. The account page shows and changes both.
      const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
      await savePreferences({ timezone, weekly_email: weeklyEmail });
      router.push("/");
    });
  }

  const count = selected.size;
  const sections = { selected, toggle };
  return (
    <div className="flex flex-col gap-8">
      {picks.from_work.length === 0 && (
        <Notice title="No suggestions from your work yet">
          Go back to add a PDF, a link or a few words, and Rumi will suggest topics from them. Or pick from the lists below.
        </Notice>
      )}
      <Section id="from-work" title="From your work" topics={picks.from_work} {...sections} />
      <Section
        id="hottest"
        title="Hottest"
        note="The topics most chosen on Rumi, apart from the ones above and below."
        topics={picks.hottest}
        {...sections}
      />
      <Section id="labs" title="Labs and companies" topics={picks.labs} {...sections} />
      <Section id="nearby" title="Nearby" note="Close to the topics suggested for you." topics={picks.nearby} {...sections} />

      <section className="flex flex-col gap-3">
        <TopicSearch label="Anything else" onPick={pickFromSearch} isChosen={(id) => selected.has(id)} />
        {extra.length > 0 && (
          <div className="flex flex-wrap gap-2" aria-label="Added from the search">
            {extra.map((topic) => (
              <TopicChip key={topic.id} topic={topic} pressed={selected.has(topic.id)} onClick={() => toggle(topic)} />
            ))}
          </div>
        )}
      </section>

      <label className="flex items-start gap-3">
        <input
          type="checkbox"
          checked={weeklyEmail}
          onChange={(e) => setWeeklyEmail(e.target.checked)}
          className="mt-1 size-4 shrink-0 accent-ink"
        />
        <span>
          Email me my top papers each week
          <span className="block text-meta text-grey">You can choose the day and time in your account.</span>
        </span>
      </label>

      {error && <Notice tone="error" title={error} />}

      <div className="flex flex-wrap items-center justify-between gap-4 border-t border-line pt-6">
        <p className="text-grey" aria-live="polite">
          {count === 0
            ? "Pick at least one topic."
            : `${count} ${count === 1 ? "topic" : "topics"} selected. You can change them any time.`}
        </p>
        <Button variant="primary" onClick={build} disabled={count === 0 || building}>
          {building ? "Building…" : "Build my front page"}
        </Button>
      </div>
    </div>
  );
}
