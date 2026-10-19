// Server actions: functions that run on the Next.js server but are called from the browser
// (a form's action, a button's click). They call the API from the server, so the browser
// never needs the API's address, which inside Docker is only reachable by the frontend.
"use server";

import { redirect } from "next/navigation";
import { apiPost } from "@/lib/api";

// Onboarding form (ticket #4): save the profile, then open the digest.
export async function saveProfile(formData) {
  await apiPost("/profile", {
    interests: formData.get("interests"),
    weekly_email: formData.get("weekly_email") === "on", // a checked box sends "on"
    timezone: formData.get("timezone") || "UTC",
  });
  redirect("/digest");
}

// 👍/👎 on a paper (tickets #5 and #6).
export async function sendFeedback(itemId, vote) {
  await apiPost("/feedback", { item_id: itemId, vote });
}
