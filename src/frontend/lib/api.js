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
