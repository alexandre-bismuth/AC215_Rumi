// Firebase Authentication in the browser: the Google and GitHub sign-in windows, and the signed-in
// user's ID token, which the API checks (src/api/users.py). Only client components use it.
import { getApp, getApps, initializeApp } from "@firebase/app";
import { getAuth } from "@firebase/auth";

const PROJECT = "rumi-ac215"; // our Firebase project, the same as the API's

// apiKey is Firebase's web key: public by design (every browser gets it), but kept out of the
// repository and passed from the server (app/layout.js reads FIREBASE_API_KEY).
export function firebaseAuth(apiKey) {
  const app = getApps().length
    ? getApp()
    : initializeApp({ apiKey, authDomain: `${PROJECT}.firebaseapp.com`, projectId: PROJECT });
  return getAuth(app);
}
