// Server actions: functions that run on the Next.js server but are called from the browser
// (a form's action, a button's click). They call the API from the server, so the browser
// never needs the API's address, which inside Docker is only reachable by the frontend.
"use server";

import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { SESSION_COOKIE, apiGet, apiPost } from "@/lib/api";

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

// "next" comes from the URL, so only a path on this site: "//other.example" would leave it.
function sitePath(next) {
  return typeof next === "string" && /^\/(?![/\\])/.test(next) ? next : null;
}

const SIGN_IN_ERRORS = {
  401: "Rumi couldn't check this sign-in. Try again.",
  403: "This account gave Rumi no email address, which the weekly email needs. Use the other provider, or add an email to this account.",
};

// After a sign-in in the browser: the API checks the token, then the session starts. Returns
// { go }, where to go: back where they were (`next`), or their digest, or onboarding if they have
// no profile. The browser then loads that page in full, so the top bar sees the new session.
export async function startSession(token, next) {
  const me = await apiGet("/me", { token });
  if (me.status !== 200) {
    return { error: SIGN_IN_ERRORS[me.status] ?? "Rumi's server isn't answering. Try again in a minute." };
  }
  await setSession(token);
  const profile = await apiGet("/profile", { token });
  return { go: sitePath(next) ?? (profile.status === 200 ? "/digest" : "/") };
}

// Firebase renewed the token (hourly, while a page is open): keep the new one.
export async function refreshSession(token) {
  await setSession(token);
}

export async function endSession() {
  (await cookies()).delete(SESSION_COOKIE);
}

// --- Onboarding and 👍/👎 ---

// POST the profile; returns the API's status when it refuses (0 if it can't be reached).
async function postProfile(profile) {
  try {
    await apiPost("/profile", profile);
    return 200;
  } catch (error) {
    return error.status;
  }
}

const SAVE_ERRORS = {
  401: "Not saved: your sign-in has expired.",
  409: "Not saved: this email address already belongs to another Rumi account.",
  422: "Not saved: describe your research in at least a few words.",
};

// Onboarding form (ticket #4): save the profile, then open the digest. Called through
// useActionState (components/OnboardingForm.js): on failure it returns what the form shows,
// the message and the text the user typed, so nothing they wrote is lost.
export async function saveProfile(previous, formData) {
  const profile = {
    interests: (formData.get("interests") || "").trim(),
    weekly_email: formData.get("weekly_email") === "on", // a checked box sends "on"
    timezone: formData.get("timezone") || "UTC",
  };
  let status = await postProfile(profile);
  // The API refuses a time zone it doesn't know (422), and its list isn't the browser's: rather
  // than lose the description, save it with UTC. A blank description fails again, as it should.
  if (status === 422 && profile.timezone !== "UTC") {
    status = await postProfile({ ...profile, timezone: "UTC" });
  }
  if (status === 200) {
    redirect("/digest");
  }
  const error = SAVE_ERRORS[status] ?? "Not saved: Rumi's server isn't answering. Try again in a minute.";
  return { error, signIn: status === 401, interests: profile.interests, weekly_email: profile.weekly_email };
}

// 👍/👎 on a paper (tickets #5 and #6). Returns { ok } rather than throwing, so the buttons can
// say whether the vote was saved, and { signIn: true } when the sign-in has expired.
export async function sendFeedback(itemId, vote) {
  try {
    await apiPost("/feedback", { item_id: itemId, vote });
    return { ok: true };
  } catch (error) {
    return { ok: false, signIn: error.status === 401 };
  }
}
