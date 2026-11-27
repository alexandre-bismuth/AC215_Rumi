// Server actions for /admin: approve or decline a request for the Gemini features. The API checks
// that the signed-in user is an admin (src/api/invites.py).
"use server";

import { revalidatePath } from "next/cache";
import { apiPost } from "@/lib/api";

// Firebase uids: letters, digits and a few signs, 128 characters at most. Anything else from the
// browser stays out of the API path.
const UID = /^[\w.-]{1,128}$/;

// decision: "approve" or "decline". Returns { ok }, and { gone: true } when the request was
// decided meanwhile (by another admin, or another tab).
export async function decide(userId, decision) {
  if (!UID.test(userId) || !["approve", "decline"].includes(decision)) {
    return { ok: false };
  }
  try {
    await apiPost(`/admin/gemini/${userId}`, { decision });
  } catch (error) {
    return { ok: false, gone: error.status === 409 };
  } finally {
    revalidatePath("/admin");
  }
  return { ok: true };
}
