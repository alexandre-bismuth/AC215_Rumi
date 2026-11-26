// The sign-in page's buttons: Google or GitHub, in a Firebase pop-up window. Then startSession
// (app/actions.js) has the API check the token, keeps it in the session cookie and moves on.
// "use client": the pop-up and Firebase's saved sign-in only exist in the browser.
"use client";

import { GithubAuthProvider, GoogleAuthProvider, linkWithCredential, signInWithPopup, signOut } from "@firebase/auth";
import { useEffect, useState } from "react";
import { endSession, startSession } from "@/app/actions";
import { firebaseAuth } from "@/lib/firebase";

const PROVIDERS = { Google: GoogleAuthProvider, GitHub: GithubAuthProvider };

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

  // The API checks the token and the session starts, then the next page loads in full.
  async function finish(user) {
    const outcome = await startSession(await user.getIdToken(), next);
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
    const auth = firebaseAuth(apiKey);
    auth
      .authStateReady()
      .then(async () => {
        if (auth.currentUser) {
          await finish(auth.currentUser);
        } else {
          await endSession();
          setStep("idle");
        }
      })
      .catch(async (e) => {
        // e.g. offline, or the account was deleted: start over with the buttons.
        await signOut(auth).catch(() => {});
        await endSession().catch(() => {});
        setError(`Your saved sign-in couldn't be renewed (${e.code ?? e.message}). Sign in again.`);
        setStep("idle");
      });
    // Once, when the page opens; finish only uses props that don't change on this page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function signIn(name) {
    setError(null);
    setStep("working");
    try {
      const { user } = await signInWithPopup(firebaseAuth(apiKey), provider(name));
      if (link) {
        // The same person: their `from` sign-in now opens this account too.
        await linkWithCredential(user, link.credential).catch((e) => console.warn("not linked:", e.code));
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

  return (
    <>
      {step === "checking" && <p className="note" role="status">Checking for a saved sign-in…</p>}
      {step === "working" && <p className="note" role="status">Signing you in…</p>}
      {link && (
        <p className="placeholder" role="alert">
          {link.email ?? "This email"} already has a Rumi account through {link.other}. Continue with{" "}
          {link.other} to open it: your {link.from} sign-in will then open it too.
        </p>
      )}
      {error && <p className="placeholder error" role="alert">{error}</p>}
      {Object.keys(PROVIDERS).map((name) => (
        <button
          key={name}
          type="button"
          className="provider"
          disabled={step !== "idle" || (link !== null && name !== link.other)}
          onClick={() => signIn(name)}
        >
          Continue with {name}
        </button>
      ))}
    </>
  );
}
