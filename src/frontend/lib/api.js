// Everything the frontend needs to talk to the Rumi API lives here,
// so pages never build URLs themselves. Server only: it reads the session cookie.
import { cookies } from "next/headers";
import { redirect } from "next/navigation";

// Where the API runs. Read at request time on the server, so the same Docker
// image works locally (http://localhost:9000) and in docker compose
// (http://api:9000) by changing one environment variable.
export function apiUrl() {
  return process.env.API_URL || "http://localhost:9000";
}

// The cookie holding the signed-in user's Firebase ID token (set by app/actions.js). httpOnly: the
// browser's JavaScript can't read it, and only this server sends it on, to the API.
export const SESSION_COOKIE = "rumi_session";

// On Cloud Run the API is private: Cloud Run lets a request through only if it carries an
// identity token of an account allowed to call it (the frontend's service account). With
// API_AUTH=google, each call gets one from the metadata server, which answers only inside
// Google Cloud. The token goes in X-Serverless-Authorization, which Cloud Run checks, so
// Authorization carries the user's own sign-in.
const serviceToken = { value: "", expires: 0 };

async function serviceHeaders() {
  if (process.env.API_AUTH !== "google") {
    return {}; // locally and in Docker Compose the API needs no token
  }
  if (Date.now() > serviceToken.expires) {
    const url =
      "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity" +
      `?audience=${encodeURIComponent(apiUrl())}`;
    const res = await fetch(url, { headers: { "Metadata-Flavor": "Google" }, cache: "no-store" });
    if (!res.ok) {
      throw new Error(`metadata server answered ${res.status}`);
    }
    serviceToken.value = await res.text();
    serviceToken.expires = Date.now() + 50 * 60 * 1000; // tokens last 1 hour; renew after 50 minutes
  }
  return { "X-Serverless-Authorization": `Bearer ${serviceToken.value}` };
}

// The headers of a call to the API: the service token on Cloud Run, and the user's sign-in, from
// the session cookie unless a token is given (app/actions.js checks a new one before saving it).
async function authHeaders(token) {
  const signIn = token ?? (await cookies()).get(SESSION_COOKIE)?.value;
  return { ...(await serviceHeaders()), ...(signIn && { Authorization: `Bearer ${signIn}` }) };
}

// The API answered 401: the visitor isn't signed in, or their sign-in expired. Opens the sign-in
// page, which brings them back to `page` afterwards. Call it outside any try block: redirect()
// works by throwing.
export function signInFirst(page) {
  redirect(`/signin?next=${encodeURIComponent(page)}`);
}

// Ask the API whether it is up. Returns true or false and never throws,
// so a missing API shows a message instead of crashing the page.
export async function isApiUp() {
  try {
    const res = await fetch(`${apiUrl()}/health`, {
      headers: await serviceHeaders(),
      cache: "no-store", // always ask again; never reuse an old answer
      signal: AbortSignal.timeout(2000), // give up after 2 seconds
    });
    return res.ok;
  } catch {
    return false;
  }
}

// GET a JSON route. Returns { status, data }: data is null when the API is down
// (status 0) or answers with an error (e.g. 401 or 404), so pages can show a message.
export async function apiGet(path, { token } = {}) {
  try {
    const res = await fetch(`${apiUrl()}${path}`, { headers: await authHeaders(token), cache: "no-store" });
    return { status: res.status, data: res.ok ? await res.json() : null };
  } catch {
    return { status: 0, data: null };
  }
}

// GET a route that answers with HTML (the email preview). Returns { status, text }, as apiGet.
export async function apiGetText(path) {
  try {
    const res = await fetch(`${apiUrl()}${path}`, { headers: await authHeaders(), cache: "no-store" });
    return { status: res.status, text: res.ok ? await res.text() : null };
  } catch {
    return { status: 0, text: null };
  }
}

// POST, PUT, PATCH or DELETE a JSON body. Throws if the API refuses, so the caller can show an
// error; the error's status is the API's answer (e.g. 422, a body the API refused), or 0 when it
// can't be reached. Returns the API's JSON answer, or null when it has none (204).
async function apiSend(method, path, body) {
  let res;
  try {
    res = await fetch(`${apiUrl()}${path}`, {
      method,
      headers: { "Content-Type": "application/json", ...(await authHeaders()) },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw Object.assign(new Error(`API not reachable for ${method} ${path}`), { status: 0 });
  }
  if (!res.ok) {
    throw Object.assign(new Error(`API answered ${res.status} to ${method} ${path}`), { status: res.status });
  }
  return res.status === 204 ? null : res.json();
}

export const apiPost = (path, body) => apiSend("POST", path, body);
export const apiPut = (path, body) => apiSend("PUT", path, body);
export const apiPatch = (path, body) => apiSend("PATCH", path, body);
export const apiDelete = (path) => apiSend("DELETE", path);

// The headers a route handler needs to call the API itself, e.g. to pass on an uploaded file:
// the Cloud Run token and the user's sign-in.
export async function apiHeaders() {
  return authHeaders();
}

// Any call to the API with the user's sign-in and the Cloud Run token, returning the raw Response:
// for a route handler that passes a request body on unread, such as an uploaded PDF (server
// actions take 1 MB at most). `init` is fetch's; a streamed body needs `duplex: "half"`.
export async function apiFetch(path, init = {}) {
  return fetch(`${apiUrl()}${path}`, {
    cache: "no-store",
    ...init,
    headers: { ...(await authHeaders()), ...init.headers },
  });
}

// POST a JSON body and return the API's raw Response, unread, for a route handler to pass on a
// streamed answer (the chat): server actions can't stream. `signal` stops it when the reader
// leaves. Throws, as apiPost, only when the API can't be reached; the caller reads res.status.
export async function apiStream(path, body, { signal } = {}) {
  try {
    return await fetch(`${apiUrl()}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(await authHeaders()) },
      body: JSON.stringify(body),
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (error.name === "AbortError") {
      throw error;
    }
    throw Object.assign(new Error(`API not reachable for POST ${path}`), { status: 0 });
  }
}
