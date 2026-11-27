// "Sign out" on the account page: Firebase forgets the sign-in in this browser, then the session
// ends and the landing page opens (leave, in app/account/actions.js).
"use client";

import { signOut } from "@firebase/auth";
import { leave } from "@/app/account/actions";
import { Button } from "@/components/ui";
import { firebaseAuth } from "@/lib/firebase";

export default function SignOutButton({ apiKey }) {
  async function signOutHere() {
    // The session ends even if Firebase's sign-out fails, so the button never does nothing.
    await signOut(firebaseAuth(apiKey)).catch((error) => console.error("Firebase didn't sign out:", error));
    await leave("signOut");
  }
  return <Button onClick={signOutHere}>Sign out</Button>;
}
