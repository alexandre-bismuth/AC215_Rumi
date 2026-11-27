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

// The research areas and labs shown before "Show all": the hottest, then a spread across fields.
// Search still finds every topic, and a followed one is always shown.
const FEATURED = new Set([
  // research areas
  "reasoning-models", "large-language-models", "ai-agents", "rl-verifiable-rewards", "multimodal-models",
  "interpretability", "retrieval-augmented-generation", "code-generation", "long-context", "mixture-of-experts",
  "diffusion-models", "ai-safety", "world-models", "efficient-inference", "llm-evaluation", "robot-learning",
  "computer-use-agents", "llm-memory", "preference-optimization", "research-agents", "tool-use", "math-reasoning",
  "retrieval-and-embeddings", "recommender-systems", "question-answering", "knowledge-graphs", "fine-tuning",
  "synthetic-data", "scaling-laws", "quantization", "alignment", "image-generation", "video-generation", "3d-vision",
  "speech", "reinforcement-learning", "graph-neural-networks", "causal-inference", "time-series", "ai-for-science",
  // labs and companies
  "openai", "google-deepmind", "anthropic", "meta-ai", "deepseek", "qwen", "nvidia", "mistral-ai", "ai2",
  "microsoft-research", "hugging-face", "stanford-ai", "google-research", "apple", "xai", "bytedance-seed",
  "mit-csail", "berkeley-ai", "cmu", "tsinghua",
]);

export default function TopicBrowser({ topics, catalog = false }) {
  const [all, setAll] = useState({ area: false, lab: false }); // "Show all" pressed, per kind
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
  // One kind's topics: the featured and followed ones, or all of them once "Show all" is pressed.
  const shortList = (kind, label) => {
    const list = topics.filter((t) => t.kind === kind);
    const shown = all[kind] ? list : list.filter((t) => FEATURED.has(t.id) || followed.has(t.id));
    return (
      <>
        {chips(shown)}
        {shown.length < list.length || all[kind] ? (
          <button
            type="button"
            onClick={() => setAll((now) => ({ ...now, [kind]: !now[kind] }))}
            className="self-start text-meta text-grey underline hover:text-ink"
          >
            {all[kind] ? "Show fewer" : `Show all ${list.length} ${label}`}
          </button>
        ) : null}
      </>
    );
  };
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
            {shortList("area", "research areas")}
          </section>
          <section aria-labelledby="labs" className="flex flex-col gap-3">
            <h2 id="labs" className="text-title font-semibold">Labs and companies</h2>
            {shortList("lab", "labs and companies")}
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
