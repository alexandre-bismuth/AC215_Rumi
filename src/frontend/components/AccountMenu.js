// The top bar's account corner: a round button with the user's initial that opens a small menu
// (their email, Account, Sign out), or a "Sign in" button. It also keeps the session cookie
// current: Firebase renews the hour-long token while a page is open, and each new token goes to
// refreshSession. Without a Firebase key (make app), sign-in is off and it links to the account.
// "use client": Firebase's sign-in state and the open/closed menu live in the browser.
"use client";

import { onIdTokenChanged, signOut } from "@firebase/auth";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { endSession, refreshSession } from "@/app/actions";
import { Button } from "@/components/ui";
import { firebaseAuth } from "@/lib/firebase";

// The expiry (seconds) of the token in the session cookie, as this tab last set or saw it. Kept
// outside the component: the top bar stays mounted across pages, and so does this.
let cookieExpiry = null;

const MENU_ITEM = "block w-full rounded px-3 py-2 text-left text-body text-ink no-underline hover:bg-line";

export default function AccountMenu({ apiKey, sessionExpiry }) {
  const [email, setEmail] = useState(null);
  const pathname = usePathname();
  // The page the menu was opened on: it is open only there, so moving to another page closes it.
  const [openOn, setOpenOn] = useState(null);
  const open = openOn === pathname;
  const setOpen = (value) => setOpenOn(value ? pathname : null);
  const router = useRouter();
  const box = useRef(null);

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

  // The menu also closes on a click outside it, and on Escape (focus back on its button).
  useEffect(() => {
    if (!open) {
      return undefined;
    }
    const onClick = (event) => box.current?.contains(event.target) || setOpenOn(null);
    const onKey = (event) => {
      if (event.key === "Escape") {
        setOpenOn(null);
        box.current?.querySelector("button")?.focus();
      }
    };
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  async function leave() {
    cookieExpiry = null; // so the listener above doesn't end the session a second time
    await endSession(); // the server forgets the sign-in first, even if Firebase's sign-out fails
    await signOut(firebaseAuth(apiKey)).catch(() => {});
    router.push("/signin");
  }

  if (pathname === "/signin") {
    return null;
  }
  if (!apiKey) {
    return <Button href="/account" variant="quiet" className="h-10">Account</Button>;
  }
  if (!email) {
    return <Button href="/signin" variant="secondary" size="sm">Sign in</Button>;
  }
  return (
    <div ref={box} className="relative">
      <button
        type="button"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls="account-menu"
        aria-label={`Account: ${email}`}
        onClick={() => setOpen(!open)}
        className="grid size-10 place-items-center rounded-full border border-edge bg-raised font-semibold text-ink uppercase hover:border-ink"
      >
        {email[0]}
      </button>
      {open && (
        <div id="account-menu" className="absolute right-0 z-20 mt-2 w-64 rounded-lg border border-edge bg-raised p-2 shadow-lg shadow-ground/60">
          <p className="truncate px-3 py-2 text-meta text-grey">{email}</p>
          <Link href="/account" className={MENU_ITEM}>Account</Link>
          <button type="button" onClick={leave} className={MENU_ITEM}>Sign out</button>
        </div>
      )}
    </div>
  );
}
