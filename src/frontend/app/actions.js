// Server actions: functions that run on the Next.js server but are called from the browser
// (a form's action, a button's click). They call the API from the server, so the browser
// never needs the API's address, which inside Docker is only reachable by the frontend.
"use server";

import { cookies, headers } from "next/headers";
import { SESSION_COOKIE, apiDelete, apiGet, apiPost } from "@/lib/api";
import { checkItemId } from "@/lib/ids";

// --- Sign-in session (components/SignInButtons.js, components/AccountMenu.js) ---

const MONTH = 30 * 24 * 60 * 60; // seconds

// The session cookie holds the Firebase ID token. The token lasts an hour, the cookie a month: an
// expired token gets a 401 from the API, and the sign-in page then gets a fresh one from Firebase
// without asking. Dropping the cookie instead would quietly turn a signed-in user into the
// development user where sign-in is optional.
async function setSession(token) {
  const secure = (await headers()).get("x-forwarded-proto") === "https"; // Cloud Run, not localhost
  (await cookies()).set(SESSION_COOKIE, token, { httpOnly: true, secure, sameSite: "lax", path: "/", maxAge: MONTH });
}

// "next" comes from the URL, so only a path on this site. Resolved as the browser would, since it
// ignores tabs and newlines: "/\t/other.example" means "//other.example", which would leave the site.
function sitePath(next) {
  if (typeof next !== "string" || !next.startsWith("/")) return null;
  try {
    const url = new URL(next, "https://rumi.invalid");
    return url.origin === "https://rumi.invalid" ? url.pathname + url.search + url.hash : null;
  } catch {
    return null;
  }
}

const SIGN_IN_ERRORS = {
  401: "Rumi couldn't check this sign-in. Try again.",
  403: "This account gave Rumi no email address, which the twice-weekly email needs. Use the other provider, or add an email to this account.",
};

// The API checks the token (GET /me), and only a token it accepts is kept. Returns its status.
async function keepIfValid(token) {
  const { status } = await apiGet("/me", { token });
  if (status === 200) {
    await setSession(token);
  }
  return status;
}

// After a sign-in in the browser: the API checks the token, then the session starts. Returns
// { go }, where to go: back where they were (`next`), or their digest, or onboarding if they have
// no profile. The browser then loads that page in full, so the top bar sees the new session.
export async function startSession(token, next) {
  const status = await keepIfValid(token);
  if (status !== 200) {
    return { error: SIGN_IN_ERRORS[status] ?? "Rumi's server isn't answering. Try again in a minute." };
  }
  return { go: sitePath(next) ?? "/" }; // "/" sends a new user on to onboarding (app/page.js)
}

// Firebase renewed the token (hourly, while a page is open): keep the new one. Returns whether it
// was kept, so the account menu tries again with the next token if not.
export async function refreshSession(token) {
  return (await keepIfValid(token)) === 200;
}

export async function endSession() {
  (await cookies()).delete(SESSION_COOKIE);
}

// --- Onboarding and 👍/👎 ---

// 👍/👎 on a paper (tickets #5 and #6), or null to take the vote back. Returns { ok } rather than
// throwing, so the buttons can say whether the vote was saved, and { signIn: true } when the
// sign-in has expired.
export async function sendFeedback(itemId, vote) {
  const id = checkItemId(itemId); // from the browser: checked before it goes into a path
  if (!id) {
    return { ok: false };
  }
  try {
    await (vote ? apiPost("/feedback", { item_id: id, vote }) : apiDelete(`/feedback/${encodeURIComponent(id)}`));
    return { ok: true };
  } catch (error) {
    return { ok: false, signIn: error.status === 401 };
  }
}

// --- Gemini, invite-only (components/gemini/GeminiAccess.js) ---

// Ask for the Gemini features. Returns the user's access as the API now has it ({ state, left,
// ... }), { signIn: true } when the sign-in has expired, or null when the request failed.
export async function requestGemini() {
  try {
    return await apiPost("/gemini/request");
  } catch (error) {
    return error.status === 401 ? { signIn: true } : null;
  }
}
