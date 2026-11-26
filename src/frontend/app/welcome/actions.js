// Server actions for onboarding, /topics and the account's sources and topics: each calls the API
// from the server and returns { data } or { error, signIn }, so a screen can say what went wrong
// in place. PDFs don't come through here (server actions take 1 MB at most): see ./upload/route.js.
"use server";

import { apiFetch } from "@/lib/api";
import { checkPathId } from "@/lib/ids";

const OFFLINE = "Rumi's server isn't answering. Try again in a minute.";

// The words a screen shows for an API error. The API's own message is shown when it wrote one for
// people (a connector's "GitHub has no user named ada."); a list of field errors is not.
function messageFor(status, detail) {
  if (status === 401) {
    return "Your sign-in has expired. Sign in again to continue.";
  }
  if ([409, 413, 422].includes(status) && typeof detail === "string") {
    return detail;
  }
  if (status === 0 || status >= 500) {
    return OFFLINE;
  }
  return "That didn't work. Check what you typed and try again.";
}

// A call to the API with a JSON body. Reads the error's text too, unlike lib/api.js's apiSend.
async function call(method, path, body) {
  let res;
  try {
    res = await apiFetch(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    return { error: OFFLINE };
  }
  const data = await res.json().catch(() => null);
  if (res.ok) {
    return { data };
  }
  return { error: messageFor(res.status, data?.detail), signIn: res.status === 401 };
}

// --- Sources (step 1, /account/sources) ---

// GitHub ("github"), Semantic Scholar ("scholar") or any page ("link"): a username or a link.
export async function addSource(kind, value) {
  if (!["github", "scholar", "link"].includes(kind)) {
    return { error: "Rumi can't read this kind of source." };
  }
  return call("POST", `/sources/${kind}`, { value });
}

// Notes read in the browser from a folder: only their text comes here.
export async function addNotes(title, text, notes) {
  return call("POST", "/sources/notes", { title, text, notes });
}

// Ids come from the browser: checked before they go into the path (lib/ids.js).
const NO_SUCH = { error: "That didn't work. Reload the page and try again." };

export async function removeSource(id) {
  const sourceId = checkPathId(id);
  return sourceId ? call("DELETE", `/sources/${encodeURIComponent(sourceId)}`) : NO_SUCH;
}

export async function saveDescription(text) {
  return call("PUT", "/sources/description", { text });
}

// --- Topics (step 2, /topics, /account/topics) ---

export async function searchTopics(query) {
  return call("GET", `/topics/search?q=${encodeURIComponent(query)}`);
}

export async function followTopic(id, follow) {
  const topicId = checkPathId(id);
  return topicId ? call(follow ? "PUT" : "DELETE", `/topics/followed/${encodeURIComponent(topicId)}`) : NO_SUCH;
}

// The browser's time zone and the weekly-email choice, saved with the account's preferences
// (PATCH /me/preferences, lane D's). A zone the API doesn't know is left out rather than lost.
export async function savePreferences({ timezone, weekly_email }) {
  const saved = await call("PATCH", "/me/preferences", { timezone, weekly_email });
  return saved.error ? call("PATCH", "/me/preferences", { weekly_email }) : saved;
}

// Step 2's "Build my front page": follow exactly these topics (the page then opens the front page).
export async function followOnly(ids) {
  return call("PUT", "/topics/followed", { ids });
}
