// Server actions for the paper page's chat (components/chat/). Its conversations and answers go
// through a route handler instead (app/items/[id]/chat/route.js), since answers stream.
"use server";

import { apiDelete, apiGet, apiPut } from "@/lib/api";
import { checkItemId } from "@/lib/ids";

// The API path of a paper's chat, or null: the id and the mode come from the browser, so only a
// paper's id (lib/ids.js) and one of the two modes go into the path.
function chatPath(itemId, mode) {
  const id = checkItemId(itemId);
  return id && ["paper", "research"].includes(mode) ? `/chat/${encodeURIComponent(id)}` : null;
}

// Three questions to start a conversation with; [] if there are none to be had: the chat works
// without them.
export async function getSuggestions(itemId, mode) {
  const path = chatPath(itemId, mode);
  const { data } = path ? await apiGet(`${path}/suggestions?mode=${mode}`) : {};
  return data ?? [];
}

// Start over: delete one conversation. Returns { ok }.
export async function clearConversation(itemId, mode) {
  const path = chatPath(itemId, mode);
  if (!path) {
    return { ok: false };
  }
  try {
    await apiDelete(`${path}/${mode}`);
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
