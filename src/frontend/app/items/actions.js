// Server actions for the paper page's chat (components/chat/). Its conversations and answers go
// through a route handler instead (app/items/[id]/chat/route.js), since answers stream.
"use server";

import { apiDelete, apiGet, apiPut } from "@/lib/api";

// Three questions to start a conversation with; [] if there are none to be had: the chat works
// without them.
export async function getSuggestions(itemId, mode) {
  const { data } = await apiGet(`/chat/${itemId}/suggestions?mode=${mode}`);
  return data ?? [];
}

// Start over: delete one conversation. Returns { ok }.
export async function clearConversation(itemId, mode) {
  try {
    await apiDelete(`/chat/${itemId}/${mode}`);
    return { ok: true };
  } catch {
    return { ok: false };
  }
}

// How answers are pitched, for every paper: "newcomer", "practitioner" or "expert".
export async function setLevel(level) {
  try {
    await apiPut("/chat/level", { level });
    return { ok: true };
  } catch {
    return { ok: false };
  }
}
