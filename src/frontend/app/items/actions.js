// Server actions for the paper page's chat (components/chat/). The answer itself streams through a
// route handler instead (app/items/[id]/chat/route.js).
"use server";

import { apiFetch, apiGet } from "@/lib/api";

// Three questions to start a conversation with. Returns [] if they can't be had: the chat works
// without them.
export async function getSuggestions(itemId, mode) {
  const { data } = await apiGet(`/chat/${itemId}/suggestions?mode=${mode}`);
  return data ?? [];
}

// Start over: delete one conversation. Returns { ok }.
export async function clearConversation(itemId, mode) {
  try {
    const res = await apiFetch(`/chat/${itemId}/${mode}`, { method: "DELETE" });
    return { ok: res.ok };
  } catch {
    return { ok: false };
  }
}

// How answers are pitched: "newcomer", "practitioner" or "expert", for every paper.
export async function setLevel(level) {
  try {
    const res = await apiFetch("/chat/level", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ level }),
    });
    return { ok: res.ok };
  } catch {
    return { ok: false };
  }
}
