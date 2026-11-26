// The sign-in page's buttons: Google or GitHub, in a Firebase pop-up window. Then startSession
// (app/actions.js) has the API check the token, keeps it in the session cookie and moves on.
// "use client": the pop-up and Firebase's saved sign-in only exist in the browser.
"use client";

import { GithubAuthProvider, GoogleAuthProvider, linkWithCredential, signInWithPopup, signOut } from "@firebase/auth";
import { useEffect, useState } from "react";
import { endSession, startSession } from "@/app/actions";
import { Notice } from "@/components/ui";
import { firebaseAuth } from "@/lib/firebase";
import { GitHubMark, GoogleMark } from "./BrandMarks";

const PROVIDERS = { Google: GoogleAuthProvider, GitHub: GithubAuthProvider };
const MARKS = { Google: GoogleMark, GitHub: GitHubMark };

function provider(name) {
  const chosen = new PROVIDERS[name]();
  if (name === "GitHub") {
    chosen.addScope("user:email"); // the account's email, even when its profile hides it
  }
  return chosen;
}

// Firebase's error codes, in words. The pop-up closed by the user needs none: they chose to.
const ERRORS = {
  "auth/popup-blocked": "Your browser blocked the sign-in window. Allow pop-ups for this site, then try again.",
  "auth/network-request-failed": "Sign-in needs an internet connection. Check yours, then try again.",
};
const CANCELLED = ["auth/popup-closed-by-user", "auth/cancelled-popup-request", "auth/user-cancelled"];

export default function SignInButtons({ apiKey, next }) {
  // "checking": looking for a sign-in this browser kept; "idle": waiting for a click;
  // "working": a sign-in window is open, or the session is starting.
  const [step, setStep] = useState("checking");
  const [error, setError] = useState(null);
  // When the email already has an account through the other provider: { from, other, email,
  // credential }. Signing in with `other` then links `from` to the same account.
  const [link, setLink] = useState(null);

  // The API checks the token and the session starts, then the next page loads in full. A fresh
  // token: the one the API just refused (an expired session) may still look valid to Firebase.
  async function finish(user) {
    const outcome = await startSession(await user.getIdToken(true), next);
    if (outcome.go) {
      window.location.assign(outcome.go);
      return;
    }
    await signOut(firebaseAuth(apiKey));
    setError(outcome.error);
    setStep("idle");
  }

  useEffect(() => {
    // A visitor this browser has seen sign in before (Firebase keeps it), sent here because their
    // hour-long token expired: get a fresh one without asking. Anyone else: clear any old session.
    // `active`: false once the visitor has left the page, so a late answer changes nothing.
    let active = true;
    const auth = firebaseAuth(apiKey);
    auth
      .authStateReady()
      .then(async () => {
        if (!active) return;
        if (auth.currentUser) {
          await finish(auth.currentUser);
        } else {
          await endSession();
          setStep("idle");
        }
      })
      .catch(async (e) => {
        if (!active) return;
        // e.g. offline, or the account was deleted: start over with the buttons.
        await signOut(auth).catch(() => {});
        await endSession().catch(() => {});
        setError(`Your saved sign-in couldn't be renewed (${e.code ?? e.message}). Sign in again.`);
        setStep("idle");
      });
    return () => {
      active = false;
    };
    // Once, when the page opens; finish only uses props that don't change on this page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function signIn(name) {
    setError(null);
    setStep("working");
    try {
      const { user } = await signInWithPopup(firebaseAuth(apiKey), provider(name));
      if (link) {
        // The same person: their `from` sign-in now opens this account too. If that fails, the
        // error shows below and they can try again, or cancel.
        await linkWithCredential(user, link.credential);
        setLink(null);
      }
      await finish(user);
    } catch (e) {
      setStep("idle");
      if (e.code === "auth/account-exists-with-different-credential") {
        const other = name === "Google" ? "GitHub" : "Google";
        setLink({ from: name, other, email: e.customData?.email, credential: PROVIDERS[name].credentialFromError(e) });
      } else if (!CANCELLED.includes(e.code)) {
        setError(ERRORS[e.code] ?? `Sign-in with ${name} didn't work (${e.code ?? e.message}). Try again.`);
      }
    }
  }

  // Both buttons look the same, as Google asks of other providers next to its own: its dark
  // button's colours (fill #131314, 1 px #8E918F border, #E3E3E3 text), 14 px text.
  return (
    <div className="flex flex-col gap-3">
      {link && (
        <Notice
          title={`${link.email ?? "This email"} already has a Rumi account through ${link.other}.`}
          action={<button type="button" onClick={() => setLink(null)} className="text-ink underline">Cancel</button>}
        >
          Continue with {link.other} to open it: your {link.from} sign-in will then open it too.
        </Notice>
      )}
      {error && <Notice tone="error" title={error} />}
      {Object.keys(PROVIDERS).map((name) => {
        const Mark = MARKS[name];
        return (
          <button
            key={name}
            type="button"
            disabled={step !== "idle" || (link !== null && name !== link.other)}
            onClick={() => signIn(name)}
            className="flex h-11 w-full items-center justify-center gap-3 rounded-md border border-[#8E918F] bg-[#131314] px-3 text-[14px] leading-5 font-semibold text-[#E3E3E3] transition-colors hover:border-[#E3E3E3] disabled:cursor-not-allowed disabled:opacity-60"
          >
            <Mark />
            Continue with {name}
          </button>
        );
      })}
      <p role="status" className="min-h-5 text-meta text-grey">
        {step === "checking" && "Checking for a saved sign-in…"}
        {step === "working" && "Signing you in…"}
      </p>
    </div>
  );
}
