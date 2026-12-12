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

// How long a call waits for the API before it counts as down. Longer than a search on a cold
// embed service: ~45 s to wake it after it has scaled to zero, plus the API's own start.
const TIMEOUT = 90_000; // ms

// What a token (a JWT, such as the session's) says about itself, e.g. { email, exp }: read without
// checking it, so only for display and timing. null if it isn't a token.
export function tokenClaims(token) {
  try {
    return JSON.parse(Buffer.from(token.split(".")[1], "base64url").toString());
  } catch {
    return null;
  }
}

// On Cloud Run the API is private: Cloud Run lets a request through only if it carries an
// identity token of an account allowed to call it (the frontend's service account). With
// API_AUTH=google, each call gets one from the metadata server, which answers only inside
// Google Cloud. The token goes in X-Serverless-Authorization, which Cloud Run checks, so
// Authorization carries the user's own sign-in.
// The token is shared: one fetch at a time, for every call waiting meanwhile, then kept until 5
// minutes before it expires. A promise of { value, expires }.
let serviceToken = null;

async function fetchServiceToken() {
  // GCE_METADATA_HOST: Google's own libraries read it too; the tests point it at a stand-in.
  const host = process.env.GCE_METADATA_HOST || "metadata.google.internal";
  const url = `http://${host}/computeMetadata/v1/instance/service-accounts/default/identity?audience=${encodeURIComponent(apiUrl())}`;
  const res = await fetch(url, { headers: { "Metadata-Flavor": "Google" }, cache: "no-store", signal: AbortSignal.timeout(5000) });
  if (!res.ok) {
    throw new Error(`metadata server answered ${res.status}`);
  }
  const value = await res.text();
  return { value, expires: (tokenClaims(value)?.exp - 5 * 60) * 1000 }; // NaN, never kept, if it has none
}

// The service token, or null where the API needs none (locally, in Docker Compose). `refused`: a
// token Cloud Run refused, which is fetched again, unless another call already did.
async function getServiceToken(refused) {
  if (process.env.API_AUTH !== "google") {
    return null;
  }
  const current = serviceToken;
  let token = await current?.catch(() => null); // a failed fetch counts as none
  if (!token || token.value === refused || !(Date.now() < token.expires)) {
    if (serviceToken === current) {
      serviceToken = fetchServiceToken(); // the first call to find it missing or old fetches it
    }
    token = await serviceToken;
  }
  return token.value;
}

// Cloud Run's own refusal of the service token is an HTML page; the API's 401 (the user's
// sign-in) and 403 are JSON.
function refusedByCloudRun(res) {
  return [401, 403].includes(res.status) && !res.headers.get("content-type")?.includes("json");
}

// One call to the API with the service token and the user's sign-in: from the session cookie,
// unless `token` is given (app/actions.js checks a new one before saving it). It gives up after
// TIMEOUT, unless the caller passes its own `signal`. When Cloud Run refuses the service token
// (say it expired early), it is fetched again and the call made once more; a streamed body (an
// upload) can't be sent twice, so that call fails, and the next one has the new token. A second
// refusal fails the call as if the API were down, rather than sending the visitor to sign in.
async function call(path, { token, ...init } = {}) {
  const signIn = token ?? (await cookies()).get(SESSION_COOKIE)?.value;
  const send = (service) =>
    fetch(`${apiUrl()}${path}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT),
      ...init,
      headers: {
        ...init.headers,
        ...(service && { "X-Serverless-Authorization": `Bearer ${service}` }),
        ...(signIn && { Authorization: `Bearer ${signIn}` }),
      },
    });
  const service = await getServiceToken();
  let res = await send(service);
  if (service && refusedByCloudRun(res)) {
    const fresh = await getServiceToken(service);
    if (init.body === undefined || typeof init.body === "string") {
      res = await send(fresh);
    }
  }
  if (service && refusedByCloudRun(res)) {
    throw new Error(`Cloud Run refused the frontend's token (${res.status})`);
  }
  return res;
}

// A call that failed (the API down or too slow, the metadata server, a bad answer), in the
// server's log. The path without its query: a search's words stay out of the log.
function logFailure(method, path, error) {
  console.error(`API ${method} ${path.split("?")[0]} failed: ${error.cause?.code ?? error.message}`);
}

// The API answered 401: the visitor isn't signed in, or their sign-in expired. Opens the sign-in
// page, which brings them back to `page` afterwards. Call it outside any try block: redirect()
// works by throwing.
export function signInFirst(page) {
  redirect(`/signin?next=${encodeURIComponent(page)}`);
}

// Ask the API whether it is up. Returns true or false and never throws,
// so a missing API shows a message instead of crashing the page.
// An answer that it was up is kept 30 s: the footer asks on every page, and each ask is a database
// query. A "down" is never kept, so the line goes as soon as the API is back.
const UP_FOR_MS = 30_000;
let upAt = 0;

export async function isApiUp() {
  if (Date.now() - upAt < UP_FOR_MS) {
    return true;
  }
  try {
    // 10 s: the footer waits for it on its own (app/layout.js), and an API that has scaled to zero
    // takes a few seconds to start.
    const up = (await call("/health", { signal: AbortSignal.timeout(10_000) })).ok;
    if (up) {
      upAt = Date.now();
    }
    return up;
  } catch (error) {
    logFailure("GET", "/health", error);
    return false;
  }
}

// GET a JSON route. Returns { status, data }: data is null when the API is down
// (status 0) or answers with an error (e.g. 401 or 404), so pages can show a message.
export async function apiGet(path, { token } = {}) {
  try {
    const res = await call(path, { token });
    return { status: res.status, data: res.ok ? await res.json() : null };
  } catch (error) {
    logFailure("GET", path, error);
    return { status: 0, data: null };
  }
}

// GET a route that answers with HTML (the email preview). Returns { status, text }, as apiGet.
export async function apiGetText(path) {
  try {
    const res = await call(path);
    return { status: res.status, text: res.ok ? await res.text() : null };
  } catch (error) {
    logFailure("GET", path, error);
    return { status: 0, text: null };
  }
}

// POST, PUT, PATCH or DELETE a JSON body. Throws if the API refuses, so the caller can show an
// error; the error's status is the API's answer (e.g. 422, a body the API refused), or 0 when it
// can't be reached. Returns the API's JSON answer, or null when it has none (204).
async function apiSend(method, path, body) {
  let res;
  try {
    res = await call(path, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    logFailure(method, path, error);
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

// Any call to the API with the user's sign-in and the Cloud Run token, returning the raw Response:
// for a route handler that passes a request body on unread, such as an uploaded PDF (server
// actions take 1 MB at most). `init` is fetch's; a streamed body needs `duplex: "half"`, and an
// upload should pass the browser's request.signal, so a slow connection isn't cut at TIMEOUT.
export async function apiFetch(path, init = {}) {
  try {
    return await call(path, init);
  } catch (error) {
    logFailure(init.method ?? "GET", path, error);
    throw error;
  }
}

// POST a JSON body and return the API's raw Response, unread, for a route handler to pass on a
// streamed answer (the chat): server actions can't stream. `signal` stops it when the reader
// leaves; no time limit, since an answer takes as long as it takes. Throws, as apiPost, only when
// the API can't be reached; the caller reads res.status.
export async function apiStream(path, body, { signal } = {}) {
  try {
    return await call(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal,
    });
  } catch (error) {
    if (error.name === "AbortError") {
      throw error;
    }
    logFailure("POST", path, error);
    throw Object.assign(new Error(`API not reachable for POST ${path}`), { status: 0 });
  }
}
