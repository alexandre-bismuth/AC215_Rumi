// "Sign out" on the account page: Firebase forgets the sign-in in this browser, the session cookie
// goes, and the landing page opens, rendered again without the session.
"use client";

import { signOut } from "@firebase/auth";
import { useRouter } from "next/navigation";
import { endSession } from "@/app/actions";
import { Button } from "@/components/ui";
import { firebaseAuth } from "@/lib/firebase";

export default function SignOutButton({ apiKey }) {
  const router = useRouter();
  async function leave() {
    await signOut(firebaseAuth(apiKey));
    await endSession();
    router.replace("/");
    router.refresh(); // the top bar and page, rendered again without the session cookie
  }
  return <Button onClick={leave}>Sign out</Button>;
}
