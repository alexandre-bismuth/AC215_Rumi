// "Ask Rumi", an item's chat: beside the item on wide screens, below it on phones. Two modes,
// each with its own saved conversation. Chips say what Rumi reads to answer; answers stream in.
// It loads in the browser (GET /items/<id>/chat), so the item shows without waiting for it.
// `item` is what the chat needs of it: { id, kind, url, source, source_name }.
// Gemini is invite-only: a user without it sees the request (components/gemini) in its place, or,
// with saved conversations, those, read only, with the request below them.
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import GeminiAccess from "@/components/gemini/GeminiAccess";
import { Button, Notice } from "@/components/ui";
import Answer, { plainAnswer } from "./Answer";
import { QuestionChip, TextButton } from "./Chip";
import Composer from "./Composer";
import { useChat } from "./useChat";

// The modes' ids are the API's; "paper" is "About this announcement" for an announcement.
const modes = (kind) => [
  { id: "paper", label: `About this ${kind}` },
  { id: "research", label: "For my research" },
];
const LEVELS = [
  ["newcomer", "Someone new to the field"],
  ["practitioner", "Someone in the field"],
  ["expert", "An expert"],
];
// The panel's height: the screen's, less the top bar, on wide screens; most of it on phones.
const FRAME = "flex flex-col rounded-lg border border-line bg-raised";
const TALL = "h-[80svh] min-h-[28rem] @min-[60rem]:h-[calc(100svh-7rem)]";

// A grey block where something is loading. Line, not the shared Skeleton's Raised: the panel is
// Raised already.
function Placeholder({ className }) {
  return <div aria-hidden="true" className={`rounded-md bg-line motion-safe:animate-pulse ${className}`} />;
}

export default function ChatPanel({ item }) {
  const itemId = item.id;
  const [state, setState] = useState({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    let current = true;
    fetch(`/items/${encodeURIComponent(itemId)}/chat`, { cache: "no-store" })
      .then(async (res) => {
        if (!current) return;
        if (res.status === 401) return router.push(`/signin?next=${encodeURIComponent(pathname)}`);
        setState(res.ok ? { status: "ready", initial: await res.json() } : { status: "error" });
      })
      .catch(() => current && setState({ status: "error" }));
    return () => {
      current = false;
    };
  }, [itemId, attempt, router, pathname]);

  const ready = state.status === "ready";
  const saved = ready && state.initial.paper.messages.length + state.initial.research.messages.length > 0;
  if (ready && state.initial.available && (state.initial.access.state === "on" || saved)) {
    return <Chat item={item} initial={state.initial} />;
  }
  return (
    <section aria-labelledby="chat-title" aria-busy={state.status === "loading"} className={`${FRAME} gap-4 p-5`}>
      <h2 id="chat-title" className="text-title font-semibold">Ask Rumi</h2>
      {state.status === "loading" && (
        <>
          <p className="sr-only">Loading the chat…</p>
          <Placeholder className="h-11" />
          <Placeholder className="h-24" />
        </>
      )}
      {ready && !state.initial.available && (
        <p className="text-grey">The chat isn&apos;t available here: this copy of Rumi has no Gemini key.</p>
      )}
      {ready && state.initial.available && (
        <GeminiAccess initial={state.initial.access} intro="The chat is one of Rumi’s Gemini features, invite only during the beta." />
      )}
      {state.status === "error" && (
        <Notice tone="error" title="The chat can't be loaded right now." action={
          <Button size="sm" onClick={() => { setState({ status: "loading" }); setAttempt(attempt + 1); }}>Try again</Button>
        } />
      )}
    </section>
  );
}

function Chat({ item, initial }) {
  const chat = useChat(item.id, initial, item.kind);
  const MODES = modes(item.kind);
  const input = useRef(null);
  const tabs = useRef([]);
  const scroller = useRef(null);
  const atBottom = useRef(true); // follow the answer down, unless the reader scrolled up

  // Keep the newest text in view while it is written.
  const liveText = chat.live?.text;
  useEffect(() => {
    const box = scroller.current;
    if (box && atBottom.current) box.scrollTop = box.scrollHeight;
  }, [liveText, chat.thread.length, chat.mode, chat.followups]);

  const left = Math.max(0, initial.limit - chat.used);
  const titles = Object.fromEntries(initial.sections.map((s) => [s.id, s.title]));
  const using = initial[chat.mode].using;
  const last = chat.thread.at(-1);
  const ask = (text) => {
    atBottom.current = true;
    chat.send(text);
    input.current?.focus();
  };

  // Arrow keys, Home and End move between the two tabs, as screen readers expect of a tab list.
  function onTabKey(event) {
    if (!["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const other = MODES.findIndex((m) => m.id !== chat.mode);
    const i = { Home: 0, End: 1 }[event.key] ?? other;
    chat.setMode(MODES[i].id);
    tabs.current[i].focus();
  }

  return (
    <section aria-labelledby="chat-title" className={`${FRAME} ${TALL}`}>
      <div className="flex flex-col gap-3.5 border-b border-line px-5 pb-4 pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="chat-title" className="text-title font-semibold">Ask Rumi</h2>
          <label className="flex items-center gap-2 text-meta text-grey">
            Explain for
            <select
              value={chat.level}
              onChange={(event) => chat.changeLevel(event.target.value)}
              className="rounded-md border border-edge bg-ground px-2 py-1 text-ink"
            >
              {LEVELS.map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </label>
        </div>

        <div role="tablist" aria-label="Mode" className="grid grid-cols-2 rounded-lg border border-line bg-ground p-1">
          {MODES.map((m, i) => {
            const selected = m.id === chat.mode;
            return (
              <button
                key={m.id}
                ref={(element) => (tabs.current[i] = element)}
                type="button"
                role="tab"
                id={`tab-${m.id}`}
                aria-selected={selected}
                aria-controls="chat-panel"
                tabIndex={selected ? 0 : -1}
                onClick={() => chat.setMode(m.id)}
                onKeyDown={onTabKey}
                className={`min-h-9 rounded-md px-2 py-1 ${selected ? "bg-line font-semibold text-ink" : "text-grey hover:text-ink"}`}
              >
                {m.label}
              </button>
            );
          })}
        </div>

        <div className="flex flex-col gap-1.5">
          <p id="using" className="text-meta text-grey">Rumi is using</p>
          <ul aria-labelledby="using" className="flex flex-wrap gap-1.5 text-meta">
            {using.map((name) => (
              <li key={name} className="rounded-full border border-edge px-2.5 py-1">{name}</li>
            ))}
          </ul>
          {chat.mode === "research" && using.length === 1 && (
            <p className="text-meta text-grey">
              Rumi knows nothing of your work yet.{" "}
              <a href="/account/sources" className="text-ink underline">Add your sources</a> for ideas that fit it.
            </p>
          )}
        </div>
      </div>

      <div
        id="chat-panel"
        role="tabpanel"
        aria-labelledby={`tab-${chat.mode}`}
        ref={scroller}
        onScroll={(event) => {
          const box = event.currentTarget;
          atBottom.current = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
        }}
        className="flex flex-1 flex-col gap-5 overflow-y-auto px-5 py-5"
      >
        {chat.thread.length === 0 && !chat.live && !chat.off && <Suggestions chat={chat} ask={ask} kind={item.kind} />}

        {chat.thread.length > 0 && (
          <ol aria-label="Conversation" className="flex flex-col gap-5">
            {chat.thread.map((message) => (
              <li key={message.id} className={message.role === "user" ? "max-w-[85%] self-end" : ""}>
                {message.role === "user" ? (
                  <p className="whitespace-pre-wrap rounded-[10px] bg-line px-3.5 py-2.5">{message.text}</p>
                ) : (
                  <ModelMessage
                    message={message}
                    titles={titles}
                    item={item}
                    retry={message === last && !chat.busy && !chat.off ? chat.retry : null}
                  />
                )}
              </li>
            ))}
          </ol>
        )}

        {chat.live &&
          (chat.live.text ? (
            <Answer text={chat.live.text} titles={titles} item={item} />
          ) : (
            <p className="text-grey motion-safe:animate-pulse">Reading the {item.kind}…</p>
          ))}

        {!chat.busy && <Problem chat={chat} last={last} limit={initial.limit} />}

        {!chat.busy && chat.followups.length > 0 && (
          <div className="flex flex-wrap gap-2">
            {chat.followups.map((q) => (
              <QuestionChip key={q} onClick={() => ask(q)} disabled={left === 0 || chat.off}>{q}</QuestionChip>
            ))}
          </div>
        )}

        {chat.thread.length > 0 && !chat.busy && <StartOver onConfirm={chat.startOver} />}
      </div>

      <Composer
        value={chat.draft}
        onChange={chat.setDraft}
        onSend={ask}
        onStop={chat.stop}
        busy={chat.busy}
        blocked={chat.off ? "Gemini features are off" : left === 0 ? "No questions left today" : null}
        left={left}
        inputRef={input}
        kind={item.kind}
      />
      {/* Read out by screen readers: "writing an answer", then the answer once it is complete. */}
      <p role="status" className="sr-only">{chat.announcement}</p>
    </section>
  );
}

function Suggestions({ chat, ask, kind }) {
  const intro =
    chat.mode === "paper"
      ? `Ask anything about this ${kind}: what it does, how, and how far to trust it.`
      : `Ask how this ${kind} could help your work. Rumi suggests ways to use it, then discusses them.`;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-grey">{intro}</p>
      {chat.suggestions === null ? (
        <div className="flex flex-col gap-2">
          {[0, 1, 2].map((i) => <Placeholder key={i} className="h-9 w-3/4" />)}
        </div>
      ) : (
        <div className="flex flex-col items-start gap-2">
          {chat.suggestions.map((q) => (
            <QuestionChip key={q} onClick={() => ask(q)}>{q}</QuestionChip>
          ))}
        </div>
      )}
    </div>
  );
}

function ModelMessage({ message, titles, item, retry }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    await navigator.clipboard.writeText(plainAnswer(message.text, titles));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }
  return (
    <div className="flex flex-col gap-2">
      <Answer text={message.text} titles={titles} item={item} />
      <div className="flex items-center gap-4">
        {message.status === "stopped" && <span className="text-meta text-grey">Stopped</span>}
        {message.status === "failed" && <span className="text-meta text-red">Cut off by an error</span>}
        <TextButton onClick={copy}>{copied ? "Copied" : "Copy"}</TextButton>
        {retry && <TextButton onClick={retry}>Retry</TextButton>}
      </div>
    </div>
  );
}

// What went wrong with the last question, in plain words, with Retry when it can help. With
// Gemini off for this user: why, and the request block (components/gemini).
function Problem({ chat, last, limit }) {
  if (chat.off) {
    return (
      <div className="rounded-md border border-line p-4">
        <GeminiAccess key={chat.access.state} initial={chat.access} intro="Your conversations stay, but the chat can’t answer: it is one of Rumi’s Gemini features." />
      </div>
    );
  }
  if (chat.notice === "limit") {
    return (
      <Notice title="That's today's questions.">
        You&apos;ve asked {limit} questions in the last 24 hours, Rumi&apos;s daily limit. You can ask
        more once a day has passed since the first.
      </Notice>
    );
  }
  const unanswered = last?.role === "user";
  if (!chat.notice && !unanswered) return null;
  const retry = unanswered && <Button size="sm" onClick={chat.retry}>Retry</Button>;
  return chat.notice ? (
    <Notice tone="error" title={chat.notice} action={retry} />
  ) : (
    <Notice title="This question has no answer yet." action={retry} />
  );
}

// Delete this conversation, after a second click: it can't be undone.
function StartOver({ onConfirm }) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return <TextButton onClick={() => setAsking(true)} className="self-start">Start over</TextButton>;
  }
  return (
    <div className="flex items-center gap-4 text-meta">
      <span className="text-grey">Delete this conversation?</span>
      <TextButton onClick={() => { setAsking(false); onConfirm(); }} className="text-red">Delete</TextButton>
      <TextButton onClick={() => setAsking(false)}>Cancel</TextButton>
    </div>
  );
}
