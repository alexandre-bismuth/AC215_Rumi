// "Sign out" on the account page: Firebase forgets the sign-in in this browser, then the session
// ends and the landing page opens (leave, in app/account/actions.js).
"use client";

import { signOut } from "@firebase/auth";
import { leave } from "@/app/account/actions";
import { Button } from "@/components/ui";
import { firebaseAuth } from "@/lib/firebase";

export default function SignOutButton({ apiKey }) {
  async function signOutHere() {
    await signOut(firebaseAuth(apiKey));
    await leave("signOut");
  }
  return <Button onClick={signOutHere}>Sign out</Button>;
}
