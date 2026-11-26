// The account page's server actions: they run on the Next.js server and call the API from there.
// Each returns what the form shows, rather than throwing, so a failed save keeps what was typed.
"use server";

import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { SESSION_COOKIE, apiGet, apiDelete, apiPatch, apiPost } from "@/lib/api";

const ERRORS = {
  0: "Not saved: Rumi's server isn't answering. Try again in a minute.",
  401: "Not saved: your sign-in has expired. Sign in again.",
  409: "Not saved: this email address already belongs to another Rumi account.",
  422: "Not saved: Rumi couldn't read this. Check it and try again.",
};
const failed = (error) => ERRORS[error.status] ?? ERRORS[0];

// The weekly email and the time zone (PATCH /me/preferences). A disabled field isn't sent with the
// form (the day and time while the email is off): the API then keeps its saved value.
export async function savePreferences(previous, formData) {
  const change = { weekly_email: formData.get("weekly_email") === "on", timezone: formData.get("timezone") };
  for (const name of ["email_day", "email_time"]) {
    if (formData.has(name)) change[name] = formData.get(name);
  }
  try {
    return { saved: await apiPatch("/me/preferences", change) };
  } catch (error) {
    return { error: failed(error), signIn: error.status === 401 };
  }
}

// The research description (POST /profile). The profile still has its own copy of the weekly-email
// choice and time zone, which nothing reads any more: they are sent as saved, so they agree.
export async function saveDescription(previous, formData) {
  const interests = (formData.get("interests") || "").trim();
  if (!interests) {
    return { error: "Not saved: describe your research in a few words.", interests };
  }
  const { data: preferences } = await apiGet("/me/preferences");
  try {
    await apiPost("/profile", { interests, weekly_email: preferences?.weekly_email ?? false, timezone: preferences?.timezone ?? "UTC" });
    return { saved: true, interests };
  } catch (error) {
    return { error: failed(error), signIn: error.status === 401, interests };
  }
}

// Delete everything Rumi keeps about the user (DELETE /me). The session stays until leave(): the
// browser deletes the Firebase sign-in first (components/account/DeleteData.js).
export async function deleteMyData() {
  try {
    await apiDelete("/me");
    return { deleted: true };
  } catch (error) {
    const reason = error.status === 401 ? "your sign-in has expired. Sign in again" : "Rumi's server isn't answering. Try again in a minute";
    return { error: `Nothing was deleted: ${reason}.` };
  }
}

// Where each way of leaving ends: signing out on the landing page, deleting on its confirmation.
const AFTER = { signOut: "/", deleted: "/account/deleted" };

// End the session, then open a public page. Called once Firebase has signed out (or deleted the
// sign-in) in the browser, or /signin would quietly sign the user in again. The redirect matters:
// without it, Next.js renders /account again without the cookie, which sends them to /signin.
export async function leave(reason) {
  (await cookies()).delete(SESSION_COOKIE);
  redirect(AFTER[reason] ?? "/");
}
