// "Ask Rumi", the paper's chat: beside the paper on wide screens, below it on phones. Two modes,
// each with its own saved conversation. Chips say what Rumi reads to answer; answers stream in.
// `initial` is what GET /chat/<id> returned when the page was rendered (src/api/chat.py).
"use client";

import { useEffect, useRef, useState } from "react";
import Answer, { plainAnswer } from "./Answer";
import { QuestionChip, TextButton, focusRing } from "./Chip";
import Composer from "./Composer";
import { useChat } from "./useChat";

const MODES = [
  { id: "paper", label: "About this paper" },
  { id: "research", label: "For my research" },
];
const LEVELS = [
  ["newcomer", "Someone new to the field"],
  ["practitioner", "Someone in the field"],
  ["expert", "An expert"],
];

export default function Chat({ itemId, initial }) {
  const chat = useChat(itemId, initial);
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

  if (!initial.available) {
    return (
      <section aria-labelledby="chat-title" className="rounded-lg border border-line bg-raised p-5">
        <h2 id="chat-title" className="text-title font-semibold">Ask Rumi</h2>
        <p className="mt-2 text-grey">The chat isn&apos;t available here: this copy of Rumi has no Gemini key.</p>
      </section>
    );
  }

  const left = Math.max(0, initial.limit - chat.used);
  const titles = Object.fromEntries(initial.sections.map((s) => [s.id, s.title]));
  const using = initial[chat.mode].using;
  const last = chat.thread.at(-1);
  const ask = (text) => {
    atBottom.current = true;
    chat.send(text);
    input.current?.focus();
  };

  // Arrow keys move between the two tabs, as screen readers expect of a tab list.
  function onTabKey(event) {
    const moves = { ArrowRight: 1, ArrowLeft: 1, Home: 0, End: 0 };
    if (!(event.key in moves)) return;
    event.preventDefault();
    const i = event.key === "Home" ? 0 : event.key === "End" ? 1 : MODES.findIndex((m) => m.id !== chat.mode);
    chat.setMode(MODES[i].id);
    tabs.current[i].focus();
  }

  return (
    <section
      aria-labelledby="chat-title"
      className="flex h-[80svh] min-h-[28rem] flex-col rounded-lg border border-line bg-raised @min-[60rem]:h-[calc(100svh-7rem)]"
    >
      <div className="flex flex-col gap-3.5 border-b border-line px-5 pb-4 pt-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="chat-title" className="text-title font-semibold">Ask Rumi</h2>
          <label className="flex items-center gap-2 text-meta text-grey">
            Explain for
            <select
              value={chat.level}
              onChange={(event) => chat.changeLevel(event.target.value)}
              className={`rounded-md border border-edge bg-ground px-2 py-1 text-ink ${focusRing}`}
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
                className={`h-9 rounded-md ${selected ? "bg-line font-semibold text-ink" : "text-grey hover:text-ink"} ${focusRing}`}
              >
                {m.label}
              </button>
            );
          })}
        </div>

        <div className="flex flex-col gap-1.5">
          <p className="text-meta text-grey">Rumi is using</p>
          <ul className="flex flex-wrap gap-1.5 text-meta">
            {using.map((name) => (
              <li key={name} className="rounded-full border border-edge px-2.5 py-1">{name}</li>
            ))}
          </ul>
          {chat.mode === "research" && using.length === 1 && (
            <p className="text-meta text-grey">
              Rumi knows nothing of your work yet. <a href="/account/sources" className="underline hover:text-ink">Add your sources</a> for ideas that fit it.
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
        {chat.thread.length === 0 && !chat.live && (
          <Suggestions chat={chat} ask={ask} />
        )}

        {chat.thread.length > 0 && (
          <ol aria-label="Conversation" className="flex flex-col gap-5">
            {chat.thread.map((message) => (
              <li key={message.id} className={message.role === "user" ? "self-end max-w-[85%]" : ""}>
                {message.role === "user" ? (
                  <p className="whitespace-pre-wrap rounded-[10px] bg-line px-3.5 py-2.5">{message.text}</p>
                ) : (
                  <ModelMessage
                    message={message}
                    titles={titles}
                    itemId={itemId}
                    retry={message === last && !chat.busy ? chat.retry : null}
                  />
                )}
              </li>
            ))}
          </ol>
        )}

        {chat.live && (
          <div aria-hidden={!chat.live.text}>
            {chat.live.text ? (
              <Answer text={chat.live.text} titles={titles} arxivId={itemId.replace("arxiv:", "")} />
            ) : (
              <p className="text-grey motion-safe:animate-pulse">Reading the paper…</p>
            )}
          </div>
        )}

        {!chat.busy && <Notice chat={chat} last={last} limit={initial.limit} />}

        {!chat.busy && chat.followups.length > 0 && (
          <div className="flex flex-wrap gap-2" aria-label="Ask next">
            {chat.followups.map((q) => (
              <QuestionChip key={q} onClick={() => ask(q)} disabled={left === 0}>{q}</QuestionChip>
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
        blocked={left === 0}
        left={left}
        inputRef={input}
      />
      {/* Read out by screen readers: "writing an answer", then the answer once it is complete. */}
      <p role="status" className="sr-only">{chat.announcement}</p>
    </section>
  );
}

function Suggestions({ chat, ask }) {
  const intro =
    chat.mode === "paper"
      ? "Ask anything about this paper: what it does, how, and how far to trust it."
      : "Ask how this paper could help your work. Rumi suggests ways to use it, then discusses them.";
  return (
    <div className="flex flex-col gap-3">
      <p className="text-grey">{intro}</p>
      {chat.suggestions === null ? (
        <div className="flex flex-col gap-2" aria-label="Loading suggested questions">
          {[0, 1, 2].map((i) => (
            <span key={i} className="h-9 w-3/4 rounded-2xl bg-line motion-safe:animate-pulse" />
          ))}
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

function ModelMessage({ message, titles, itemId, retry }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    await navigator.clipboard.writeText(plainAnswer(message.text, titles));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }
  return (
    <div className="flex flex-col gap-2">
      <Answer text={message.text} titles={titles} arxivId={itemId.replace("arxiv:", "")} />
      <div className="flex items-center gap-4">
        {message.status === "stopped" && <span className="text-meta text-grey">Stopped</span>}
        {message.status === "failed" && <span className="text-meta text-red">Cut off by an error</span>}
        <TextButton onClick={copy}>{copied ? "Copied" : "Copy"}</TextButton>
        {retry && <TextButton onClick={retry}>Retry</TextButton>}
      </div>
    </div>
  );
}

// What went wrong with the last question, in plain words, with Retry when it can help.
function Notice({ chat, last, limit }) {
  if (chat.notice === "limit") {
    return (
      <p className="text-grey">
        You&apos;ve asked {limit} questions today, Rumi&apos;s daily limit. You can ask more tomorrow.
      </p>
    );
  }
  const unanswered = last?.role === "user";
  if (!chat.notice && !unanswered) return null;
  return (
    <div className="flex flex-wrap items-center gap-3">
      <p className={chat.notice ? "text-red" : "text-grey"}>{chat.notice ?? "No answer yet."}</p>
      {unanswered && <TextButton onClick={chat.retry} className="text-body text-ink underline">Retry</TextButton>}
    </div>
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
