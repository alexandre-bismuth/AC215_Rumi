// Everything the frontend needs to talk to the Rumi API lives here,
// so pages never build URLs themselves.

// Where the API runs. Read at request time on the server, so the same Docker
// image works locally (http://localhost:9000) and in docker compose
// (http://api:9000) by changing one environment variable.
export function apiUrl() {
  return process.env.API_URL || "http://localhost:9000";
}

// On Cloud Run the API is private: Cloud Run lets a request through only if it carries an
// identity token of an account allowed to call it (the frontend's service account). With
// API_AUTH=google, each call gets one from the metadata server, which answers only inside
// Google Cloud. The token goes in X-Serverless-Authorization, which Cloud Run checks, so
// Authorization stays free for the user's own sign-in token later.
const token = { value: "", expires: 0 };

async function authHeaders() {
  if (process.env.API_AUTH !== "google") {
    return {}; // locally and in Docker Compose the API needs no token
  }
  if (Date.now() > token.expires) {
    const url =
      "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity" +
      `?audience=${encodeURIComponent(apiUrl())}`;
    const res = await fetch(url, { headers: { "Metadata-Flavor": "Google" }, cache: "no-store" });
    if (!res.ok) {
      throw new Error(`metadata server answered ${res.status}`);
    }
    token.value = await res.text();
    token.expires = Date.now() + 50 * 60 * 1000; // tokens last 1 hour; renew after 50 minutes
  }
  return { "X-Serverless-Authorization": `Bearer ${token.value}` };
}

// Ask the API whether it is up. Returns true or false and never throws,
// so a missing API shows a message instead of crashing the page.
export async function isApiUp() {
  try {
    const res = await fetch(`${apiUrl()}/health`, {
      headers: await authHeaders(),
      cache: "no-store", // always ask again; never reuse an old answer
      signal: AbortSignal.timeout(2000), // give up after 2 seconds
    });
    return res.ok;
  } catch {
    return false;
  }
}

// GET a JSON route. Returns { status, data }: data is null when the API is down
// (status 0) or answers with an error (e.g. 404), so pages can show a message.
export async function apiGet(path) {
  try {
    const res = await fetch(`${apiUrl()}${path}`, { headers: await authHeaders(), cache: "no-store" });
    return { status: res.status, data: res.ok ? await res.json() : null };
  } catch {
    return { status: 0, data: null };
  }
}

// GET a route that answers with HTML (the email preview), as text.
export async function apiGetText(path) {
  try {
    const res = await fetch(`${apiUrl()}${path}`, { headers: await authHeaders(), cache: "no-store" });
    return res.ok ? await res.text() : null;
  } catch {
    return null;
  }
}

// POST a JSON body. Throws if the API refuses, so the caller can show an error; the error's
// status is the API's answer (e.g. 422, a body the API refused), or 0 when it can't be reached.
export async function apiPost(path, body) {
  let res;
  try {
    res = await fetch(`${apiUrl()}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(await authHeaders()) },
      body: JSON.stringify(body),
      cache: "no-store",
    });
  } catch {
    throw Object.assign(new Error(`API not reachable for POST ${path}`), { status: 0 });
  }
  if (!res.ok) {
    throw Object.assign(new Error(`API answered ${res.status} to POST ${path}`), { status: res.status });
  }
  return res.json();
}
