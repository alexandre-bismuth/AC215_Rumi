// Server actions: functions that run on the Next.js server but are called from the browser
// (a form's action, a button's click). They call the API from the server, so the browser
// never needs the API's address, which inside Docker is only reachable by the frontend.
"use server";

import { redirect } from "next/navigation";
import { apiPost } from "@/lib/api";

// POST the profile; returns the API's status when it refuses (0 if it can't be reached).
async function postProfile(profile) {
  try {
    await apiPost("/profile", profile);
    return 200;
  } catch (error) {
    return error.status;
  }
}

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
  const error =
    status === 422
      ? "Not saved: describe your research in at least a few words."
      : "Not saved: Rumi's server isn't answering. Try again in a minute.";
  return { error, interests: profile.interests, weekly_email: profile.weekly_email };
}

// 👍/👎 on a paper (tickets #5 and #6). Returns { ok } rather than throwing, so the buttons can
// say whether the vote was saved.
export async function sendFeedback(itemId, vote) {
  try {
    await apiPost("/feedback", { item_id: itemId, vote });
    return { ok: true };
  } catch {
    return { ok: false };
  }
}
