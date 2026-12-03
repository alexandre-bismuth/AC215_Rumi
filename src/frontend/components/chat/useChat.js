// The chat's state: both conversations, the answer being written, suggested questions, the day's
// count. A question goes to app/items/[id]/chat/route.js; the answer streams back as NDJSON events
// (src/api/chat.py) and is shown a few words at a time as it arrives.
"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { clearConversation, getSuggestions, setLevel as saveLevel } from "@/app/items/actions";
import { readEvents } from "./readEvents";

const NETWORK = "Rumi's server isn't answering. Check your connection, then try again.";
const REFUSED = {
  403: "The chat is off for your account. Reload the page to see why.",
  502: NETWORK,
  503: "Rumi can't answer right now. Try again in a minute.",
};
const CUT = "Rumi couldn't finish this answer.";

const both = (value) => ({ paper: value, research: value });

// Where the shown text ends next: a few more words, more when far behind so it never lags, and
// never a half-received word while the answer is still coming.
function nextEnd(received, shown, complete) {
  const words = received.slice(shown).match(complete ? /\s*\S+\s*/g : /\s*\S+\s+/g) ?? [];
  return shown + words.slice(0, Math.max(1, Math.ceil(words.length / 8))).join("").length;
}

// kind: "paper" or "announcement", for the message when the item is gone.
export function useChat(itemId, initial, kind = "paper") {
  const router = useRouter();
  const pathname = usePathname();
  const [mode, setMode] = useState("paper");
  const [threads, setThreads] = useState({
    paper: initial.paper.messages,
    research: initial.research.messages,
  });
  const [suggestions, setSuggestions] = useState(both(null)); // null until they arrive
  const [followups, setFollowups] = useState(both([]));
  const [notices, setNotices] = useState(both(null)); // what went wrong last, in plain words
  const [live, setLive] = useState(null); // the answer being written: { mode, text }
  const [draft, setDraft] = useState("");
  const [used, setUsed] = useState(initial.used);
  // Gemini for this user (src/api/invites.py). Not "on": the saved conversations show, read
  // only. It changes when a question is refused for it (403), say once the credit runs out.
  const [access, setAccess] = useState(initial.access);
  const off = access.state !== "on";
  const [level, setLevel] = useState(initial.level);
  const [announcement, setAnnouncement] = useState(""); // read out by screen readers
  const controller = useRef(null);

  const update = (setter, m, value) => setter((all) => ({ ...all, [m]: value }));

  // Suggested questions, for an empty conversation, once per mode, after the page shows: they
  // can take a second, and the page shouldn't wait for them.
  const empty = threads[mode].length === 0;
  const wanted = initial.available && !off && empty && suggestions[mode] === null;
  useEffect(() => {
    if (!wanted) return;
    let current = true;
    getSuggestions(itemId, mode).then((questions) => {
      if (current) setSuggestions((all) => ({ ...all, [mode]: questions }));
    });
    return () => {
      current = false;
    };
  }, [wanted, itemId, mode]);

  async function send(text, { retry = false } = {}) {
    const m = mode;
    update(setNotices, m, null);
    update(setFollowups, m, []);
    // A retry replaces the last answer: it is put back if the server refuses.
    const replaced = retry && threads[m].at(-1)?.role === "model" ? threads[m].at(-1) : null;
    setThreads((all) => {
      const thread = all[m];
      if (!retry) return { ...all, [m]: [...thread, { id: `new-${thread.length}`, role: "user", text }] };
      return replaced ? { ...all, [m]: thread.slice(0, -1) } : all;
    });
    setDraft("");
    setLive({ mode: m, text: "" });
    setAnnouncement("Rumi is writing an answer.");
    const abort = new AbortController();
    controller.current = abort;

    // The answer's text: received from the server, and shown so far.
    let received = "";
    let shown = 0;
    let end = null; // { status, id } once the answer has ended
    const finish = () => {
      if (received) {
        const answer = { id: end.id ?? `new-answer-${Date.now()}`, role: "model", text: received, status: end.status };
        setThreads((all) => ({ ...all, [m]: [...all[m], answer] }));
      }
      setLive(null);
      controller.current = null;
      const plain = received.replace(/\[S[\d, S]+\]|[*_`#>$]/g, "");
      // An error is read out by its notice (role="alert"), not here.
      setAnnouncement({ done: `Rumi answered: ${plain}`, stopped: "Stopped." }[end.status] ?? "");
    };
    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const reveal = () => {
      const jump = reduceMotion || end?.status === "stopped"; // Stop shows what came at once
      const next = jump ? received.length : nextEnd(received, shown, end !== null);
      if (next !== shown) {
        shown = next;
        setLive({ mode: m, text: received.slice(0, shown) });
      }
      if (end && shown >= received.length) finish();
      else requestAnimationFrame(reveal);
    };

    let response;
    try {
      response = await fetch(`/items/${encodeURIComponent(itemId)}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mode: m, text, retry }),
        signal: abort.signal,
      });
    } catch {
      // Stopped before any answer, or no network. The question may have reached the server: it
      // stays, with Retry.
      end = { status: abort.signal.aborted ? "stopped" : "failed" };
      if (!abort.signal.aborted) update(setNotices, m, NETWORK);
      return finish();
    }
    if (response.status === 401) {
      router.push(`/signin?next=${encodeURIComponent(pathname)}`); // the sign-in expired
      return;
    }
    if (!response.ok) {
      // Refused before the question was saved: it goes back in the box, to send again later.
      if (!retry) {
        setThreads((all) => ({ ...all, [m]: all[m].slice(0, -1) }));
        setDraft(text);
      } else if (replaced) {
        setThreads((all) => ({ ...all, [m]: [...all[m], replaced] }));
      }
      if (response.status === 429) setUsed(initial.limit);
      // src/api/chat.py refuses with { detail: { state } } when Gemini is off for this user, say
      // once the credit is spent: the chat then shows why, and the request block.
      const refusal = response.status === 403 ? await response.json().catch(() => null) : null;
      const state = refusal?.detail?.state;
      if (state) setAccess((current) => ({ ...current, state }));
      const notice = response.status === 429 ? "limit" : state ? "off" : null;
      update(setNotices, m, notice ?? (response.status === 404 ? `This ${kind} is no longer in Rumi.` : REFUSED[response.status]) ?? REFUSED[503]);
      end = { status: "failed" };
      return finish();
    }

    requestAnimationFrame(reveal);
    try {
      await readEvents(response, (event) => {
        if (event.type === "start") setUsed(initial.limit - event.remaining);
        if (event.type === "delta") received += event.text;
        if (event.type === "done") end = { status: "done", id: event.id };
        if (event.type === "error") {
          end = { status: "failed" };
          update(setNotices, m, CUT);
        }
        if (event.type === "followups") update(setFollowups, m, event.questions);
      });
      end ??= { status: "failed" }; // the stream closed without an end: the connection dropped
    } catch {
      end ??= { status: abort.signal.aborted ? "stopped" : "failed" };
    }
    if (end.status === "failed") update(setNotices, m, CUT);
  }

  function stop() {
    controller.current?.abort();
  }

  async function startOver() {
    const { ok } = await clearConversation(itemId, mode);
    if (!ok) return update(setNotices, mode, "This conversation couldn't be deleted. Try again.");
    update(setThreads, mode, []);
    update(setSuggestions, mode, null); // asked for again
    update(setFollowups, mode, []);
    update(setNotices, mode, null);
  }

  async function changeLevel(value) {
    const before = level;
    setLevel(value);
    const { ok } = await saveLevel(value);
    if (!ok) {
      setLevel(before);
      update(setNotices, mode, "Your choice couldn't be saved. Try again.");
    }
  }

  return {
    mode,
    setMode,
    thread: threads[mode],
    live: live?.mode === mode ? live : null,
    busy: live !== null, // one answer at a time, whichever the mode
    suggestions: suggestions[mode],
    followups: followups[mode],
    notice: notices[mode],
    draft,
    setDraft,
    used,
    access,
    off,
    level,
    announcement,
    send,
    retry: () => send("", { retry: true }),
    stop,
    startOver,
    changeLevel,
  };
}
