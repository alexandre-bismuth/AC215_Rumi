// "Delete my data": a confirmation, then everything Rumi keeps about the user is deleted, and the
// sign-in with it. The order matters:
// 1. Firebase asks Google or GitHub to confirm it's them (a pop-up). It must open on the click
//    itself, or browsers block it. It also lets step 3 delete the sign-in, which Firebase allows
//    only just after one.
// 2. The API deletes their data (deleteMyData).
// 3. Firebase deletes the sign-in, so this browser can't quietly sign them in again.
// 4. The session ends, and the confirmation page opens (leave).
// Without a Firebase key (make app), there is no sign-in: only steps 2 and 4.
// "use client": Firebase and the dialog live in the browser.
"use client";

import { deleteUser, GithubAuthProvider, GoogleAuthProvider, reauthenticateWithPopup, signOut } from "@firebase/auth";
import { useEffect, useState } from "react";
import { deleteMyData, leave } from "@/app/account/actions";
import { ConfirmDialog, Notice } from "@/components/ui";
import { firebaseAuth } from "@/lib/firebase";

const providerOf = (user) => (user.providerData[0]?.providerId === "github.com" ? new GithubAuthProvider() : new GoogleAuthProvider());
const CANCELLED = ["auth/popup-closed-by-user", "auth/cancelled-popup-request", "auth/user-cancelled"];

export default function DeleteData({ apiKey, providerName }) {
  const [error, setError] = useState(null);

  // Firebase finds the saved sign-in as the page opens, so it is there when the click comes.
  useEffect(() => {
    if (apiKey) firebaseAuth(apiKey).authStateReady();
  }, [apiKey]);

  async function confirm() {
    setError(null);
    const auth = apiKey ? firebaseAuth(apiKey) : null;
    const user = auth?.currentUser;
    if (user) {
      try {
        await reauthenticateWithPopup(user, providerOf(user));
      } catch (e) {
        if (!CANCELLED.includes(e.code)) {
          const why = e.code === "auth/user-mismatch" ? "that was a different account" : `${providerName ?? "the sign-in"} didn’t confirm (${e.code ?? e.message})`;
          setError(`Nothing was deleted: ${why}. Try again.`);
        }
        return;
      }
    }
    const outcome = await deleteMyData();
    if (outcome.error) {
      setError(outcome.error);
      return;
    }
    // The data is gone either way. If Firebase still refuses, signing out at least ends it here.
    if (user) await deleteUser(user).catch(() => signOut(auth));
    await leave("deleted");
  }

  return (
    <div className="flex flex-col items-start gap-4">
      {error && <Notice tone="error" title={error} />}
      <ConfirmDialog trigger="Delete my data" title="Delete all your data?" confirmLabel="Delete my data" onConfirm={confirm} danger>
        <p>
          Rumi deletes your account, your research description, topics and sources, saved papers,
          chats and votes, at once. This can’t be undone.
        </p>
        {apiKey && <p className="mt-2">To make sure it’s you, {providerName ?? "your sign-in provider"} asks you to confirm first.</p>}
      </ConfirmDialog>
    </div>
  );
}
