// Follow and unfollow topics, saved at each click: the user's topics, a search, and (with
// `catalog`) every topic by kind, arXiv's categories grouped by field. Used by /topics and, without
// the catalog, by /account/topics.
// "use client": each click follows or unfollows at once, and shows it before the API answers.
"use client";

import { usePathname } from "next/navigation";
import { useState } from "react";
import { followTopic } from "@/app/welcome/actions";
import { Button, EmptyState, Notice } from "@/components/ui";
import TopicChip from "./TopicChip";
import TopicSearch from "./TopicSearch";

// arXiv's archives, as fields: a category's code starts with its archive ("cs.CL", "hep-th").
const FIELDS = [
  ["Computer science", (id) => id.startsWith("cs.")],
  ["Statistics", (id) => id.startsWith("stat.")],
  ["Mathematics", (id) => id.startsWith("math.")],
  ["Electrical engineering and systems science", (id) => id.startsWith("eess.")],
  ["Quantitative biology", (id) => id.startsWith("q-bio.")],
  ["Quantitative finance", (id) => id.startsWith("q-fin.")],
  ["Economics", (id) => id.startsWith("econ.")],
  ["Physics", () => true], // the rest: astro-ph, cond-mat, hep, physics, quant-ph…
];

export default function TopicBrowser({ topics, catalog = false }) {
  const [followed, setFollowed] = useState(() => new Set(topics.filter((t) => t.followed).map((t) => t.id)));
  // Followed topics in the order they were followed here, so a new one shows at the end.
  const [order, setOrder] = useState(() => topics.filter((t) => t.followed));
  const [error, setError] = useState(null);
  const pathname = usePathname();

  async function toggle(topic) {
    const follow = !followed.has(topic.id);
    const apply = (on) => {
      setFollowed((now) => {
        const next = new Set(now);
        if (on) {
          next.add(topic.id);
        } else {
          next.delete(topic.id);
        }
        return next;
      });
      setOrder((list) => (on ? [...list.filter((t) => t.id !== topic.id), topic] : list));
    };
    setError(null);
    apply(follow); // shown at once, undone if the API refuses
    const result = await followTopic(topic.id, follow);
    if (result.error) {
      apply(!follow);
      setError(result);
    }
  }

  const mine = order.filter((t) => followed.has(t.id));
  const chips = (list) => (
    <div className="flex flex-wrap gap-2">
      {list.map((topic) => (
        <TopicChip key={topic.id} topic={topic} pressed={followed.has(topic.id)} onClick={() => toggle(topic)} />
      ))}
    </div>
  );
  const categories = topics.filter((t) => t.kind === "category");
  const grouped = FIELDS.map(([name, test]) => [name, categories.filter((t) => test(t.id))]);
  const placed = new Set();

  return (
    <div className="flex flex-col gap-10">
      {error && (
        <Notice
          tone="error"
          title={error.error}
          action={error.signIn && <Button href={`/signin?next=${encodeURIComponent(pathname)}`} size="sm">Sign in again</Button>}
        />
      )}

      <section aria-labelledby="yours" className="flex flex-col gap-3">
        <h2 id="yours" className="text-title font-semibold">Your topics</h2>
        {mine.length ? (
          <>
            <p className="text-meta text-grey">Select a topic to stop following it.</p>
            {chips(mine)}
          </>
        ) : (
          <EmptyState title="You follow no topics yet">
            Follow a few, and your front page leads with their papers.
          </EmptyState>
        )}
      </section>

      <TopicSearch label="Find a topic" onPick={toggle} isChosen={(id) => followed.has(id)} />

      {catalog ? (
        <>
          <section aria-labelledby="areas" className="flex flex-col gap-3">
            <h2 id="areas" className="text-title font-semibold">Research areas</h2>
            {chips(topics.filter((t) => t.kind === "area"))}
          </section>
          <section aria-labelledby="labs" className="flex flex-col gap-3">
            <h2 id="labs" className="text-title font-semibold">Labs and companies</h2>
            {chips(topics.filter((t) => t.kind === "lab"))}
          </section>
          <section aria-labelledby="arxiv" className="flex flex-col gap-3">
            <h2 id="arxiv" className="text-title font-semibold">arXiv categories</h2>
            {grouped.map(([name, list]) => {
              const own = list.filter((t) => !placed.has(t.id));
              own.forEach((t) => placed.add(t.id));
              return (
                <details key={name} open={name === "Computer science"} className="group rounded-lg border border-line">
                  <summary className="cursor-pointer px-4 py-3 font-semibold">
                    {name} <span className="font-normal text-grey">({own.length})</span>
                  </summary>
                  <div className="px-4 pb-4">{chips(own)}</div>
                </details>
              );
            })}
          </section>
        </>
      ) : (
        <Button href="/topics" className="self-start">Browse all topics</Button>
      )}
    </div>
  );
}
