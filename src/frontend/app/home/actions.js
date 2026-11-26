// Server actions of the home, Saved and search (components/home): they call the API from the
// server, as app/actions.js does. Each returns a result rather than throwing, so the buttons can
// say whether it worked.
"use server";

import { apiDelete, apiPost, apiPut } from "@/lib/api";
import { checkItemId } from "@/lib/ids";

// Save a paper, or remove it from the saved ones. { signIn: true } when the sign-in has expired.
export async function setSaved(itemId, saved) {
  const id = checkItemId(itemId);
  if (!id) {
    return { ok: false };
  }
  try {
    const path = `/saved/${encodeURIComponent(id)}`;
    await (saved ? apiPut(path) : apiDelete(path));
    return { ok: true };
  } catch (error) {
    return { ok: false, signIn: error.status === 401 };
  }
}

// Ask the API to write the headlines and summaries of these papers (GET /digest's texts_pending).
// Returns how many it wrote; 0 when it couldn't, and the page keeps its fallbacks.
export async function writeTexts(ids) {
  try {
    return (await apiPost("/digest/texts", { ids })).written;
  } catch {
    return 0;
  }
}
