// The top bar's account corner: the signed-in email and "Sign out", or a "Sign in" link. It also
// keeps the session cookie current: Firebase renews the hour-long token while a page is open, and
// each new token goes to refreshSession. Nothing shows without a Firebase key (sign-in off).
// "use client": Firebase's sign-in state lives in the browser.
"use client";

import { onIdTokenChanged, signOut } from "@firebase/auth";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { endSession, refreshSession } from "@/app/actions";
import { firebaseAuth } from "@/lib/firebase";

// The expiry (seconds) of the token in the session cookie, as this tab last set or saw it. Kept
// outside the component: the top bar stays mounted across pages, and so does this.
let cookieExpiry = null;

export default function AccountMenu({ apiKey, sessionExpiry }) {
  const [email, setEmail] = useState(null);
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    // The sign-in page starts the session itself (components/SignInButtons.js).
    if (!apiKey || pathname === "/signin") {
      return undefined;
    }
    cookieExpiry ??= sessionExpiry; // what the server saw in the cookie (app/layout.js)
    return onIdTokenChanged(firebaseAuth(apiKey), async (user) => {
      setEmail(user?.email ?? null);
      if (user) {
        const { token, expirationTime } = await user.getIdTokenResult();
        const expiry = Date.parse(expirationTime) / 1000;
        if (expiry !== cookieExpiry) {
          cookieExpiry = expiry;
          await refreshSession(token);
        }
      } else if (cookieExpiry) {
        cookieExpiry = null; // signed out, here or in another tab
        await endSession();
      }
    });
  }, [apiKey, pathname, sessionExpiry]);

  async function leave() {
    await signOut(firebaseAuth(apiKey));
    cookieExpiry = null;
    await endSession();
    router.push("/signin");
  }

  if (!apiKey || pathname === "/signin") {
    return null;
  }
  if (!email) {
    return <Link href="/signin" className="account">Sign in</Link>;
  }
  return (
    <div className="account">
      <span>{email}</span>
      <button type="button" onClick={leave}>Sign out</button>
    </div>
  );
}
