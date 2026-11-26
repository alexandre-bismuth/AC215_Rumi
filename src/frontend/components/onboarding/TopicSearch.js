// A search over every topic in the catalog: type "quantum", pick "Quantum mechanics". A combobox
// (WAI-ARIA's pattern): arrows move through the matches, Enter picks one, Escape closes the list.
// `isChosen(id)` marks the topics already picked; picking one again calls onPick to undo it.
// The list closes after a pick (arrows or typing open it again): left open, it hung past the page's
// end, and closing it on the next click shortened the page under the pointer, losing that click.
// "use client": it searches as the user types.
"use client";

import { useEffect, useId, useRef, useState } from "react";
import { searchTopics } from "@/app/welcome/actions";
import { Icon } from "@/components/ui";

export default function TopicSearch({ label, onPick, isChosen }) {
  const id = useId();
  const [query, setQuery] = useState("");
  const [results, setResults] = useState([]);
  const [state, setState] = useState("idle"); // idle, searching, done or error
  const [active, setActive] = useState(0);
  const [open, setOpen] = useState(false);
  const asked = useRef(0);

  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []); // no answer after the page has gone

  // Search 200 ms after the last key, and keep only the newest answer.
  function search(text) {
    clearTimeout(timer.current);
    const ask = ++asked.current;
    if (!text.trim()) {
      setResults([]);
      setState("idle");
      return;
    }
    setState("searching");
    timer.current = setTimeout(async () => {
      const found = await searchTopics(text.trim());
      if (ask === asked.current) {
        setResults(found.data ?? []);
        setState(found.error ? "error" : "done");
        setActive(0);
      }
    }, 200);
  }

  const showList = open && query.trim() !== "" && state !== "idle";
  const optionId = (i) => `${id}-option-${i}`;

  function pick(topic) {
    onPick(topic);
    setOpen(false);
  }

  return (
    <div className="relative flex max-w-[560px] flex-col gap-1.5">
      <label htmlFor={`${id}-input`} className="text-body font-semibold">{label}</label>
      <div className="flex h-11 items-center gap-2.5 rounded-md border border-edge bg-raised px-3.5 focus-within:border-blue focus-within:outline-2 focus-within:outline-blue">
        <Icon name="search" className="shrink-0 text-grey" />
        <input
          id={`${id}-input`}
          type="search"
          role="combobox"
          aria-expanded={showList}
          aria-controls={`${id}-list`}
          aria-autocomplete="list"
          aria-activedescendant={showList && results.length ? optionId(active) : undefined}
          autoComplete="off"
          spellCheck={false}
          placeholder="Search any topic"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
            search(e.target.value);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              setOpen(true);
              const step = e.key === "ArrowDown" ? 1 : -1;
              setActive((i) => (results.length ? (i + step + results.length) % results.length : 0));
            } else if (e.key === "Enter" && showList && results[active]) {
              e.preventDefault();
              pick(results[active]);
            } else if (e.key === "Escape") {
              setOpen(false);
            }
          }}
          className="min-w-0 flex-1 bg-transparent text-ink placeholder:text-grey focus:outline-none"
        />
      </div>
      <ul
        id={`${id}-list`}
        role="listbox"
        aria-label="Matching topics"
        hidden={!showList}
        className="absolute top-full z-10 mt-1.5 flex max-h-80 w-full flex-col overflow-y-auto rounded-lg border border-edge bg-raised p-1.5"
      >
        {results.map((topic, i) => {
          const chosen = isChosen(topic.id);
          return (
            <li
              key={topic.id}
              id={optionId(i)}
              role="option"
              aria-selected={i === active}
              onMouseDown={(e) => e.preventDefault()} // keep focus in the input
              onClick={() => pick(topic)}
              onMouseEnter={() => setActive(i)}
              className={`flex cursor-pointer items-center justify-between gap-3 rounded-md px-3 py-2.5 ${i === active ? "bg-line" : ""}`}
            >
              <span>
                {topic.name}
                {topic.kind === "category" && <span className="ml-2 text-meta text-grey">{topic.id}</span>}
                {topic.kind === "lab" && <span className="ml-2 text-meta text-grey">Lab or company</span>}
              </span>
              <span className="shrink-0 text-meta text-grey">{chosen ? "Added" : "Add"}</span>
            </li>
          );
        })}
        {state === "done" && results.length === 0 && (
          <li role="presentation" className="px-3 py-2.5 text-grey">No topic matches “{query.trim()}”.</li>
        )}
        {state === "searching" && results.length === 0 && (
          <li role="presentation" className="px-3 py-2.5 text-grey">Searching…</li>
        )}
        {state === "error" && (
          <li role="presentation" className="px-3 py-2.5 text-red">The search isn&apos;t answering. Try again in a minute.</li>
        )}
      </ul>
    </div>
  );
}
