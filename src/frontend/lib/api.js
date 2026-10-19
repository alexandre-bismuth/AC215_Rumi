// Everything the frontend needs to talk to the Rumi API lives here,
// so pages never build URLs themselves.

// Where the API runs. Read at request time on the server, so the same Docker
// image works locally (http://localhost:9000) and in docker compose
// (http://api:9000) by changing one environment variable.
export function apiUrl() {
  return process.env.API_URL || "http://localhost:9000";
}

// Ask the API whether it is up. Returns true or false and never throws,
// so a missing API shows a message instead of crashing the page.
export async function isApiUp() {
  try {
    const res = await fetch(`${apiUrl()}/health`, {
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
    const res = await fetch(`${apiUrl()}${path}`, { cache: "no-store" });
    return { status: res.status, data: res.ok ? await res.json() : null };
  } catch {
    return { status: 0, data: null };
  }
}

// GET a route that answers with HTML (the email preview), as text.
export async function apiGetText(path) {
  try {
    const res = await fetch(`${apiUrl()}${path}`, { cache: "no-store" });
    return res.ok ? await res.text() : null;
  } catch {
    return null;
  }
}

// POST a JSON body. Throws if the API refuses, so the caller can show an error.
export async function apiPost(path, body) {
  const res = await fetch(`${apiUrl()}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`API answered ${res.status} to POST ${path}`);
  }
  return res.json();
}
