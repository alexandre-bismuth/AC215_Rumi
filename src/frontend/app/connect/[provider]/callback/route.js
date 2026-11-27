// GET /connect/github|notion|slack/callback?code=…&state=… — where the provider sends the browser
// back. The code and state go to the API with the user's sign-in: the API checks the state was
// made for this user (CSRF), reads what was picked and revokes the token. Then back to the Rumi
// page the user came from, with the outcome. GitHub may instead ask to install its app first;
// Slack's token comes back sealed, kept in a cookie until the user picks channels.
// Every provider's app lists this URL, on the live site and on http://localhost:3000.
import { cookies } from "next/headers";
import { apiFetch } from "@/lib/api";
import { BACK, BACK_COOKIE, PROVIDERS, SLACK_COOKIE, backWith, cookieOptions, goTo } from "@/lib/connect";

const RESULTS = ["expired", "declined", "empty", "failed"]; // the API's words (connect.py)

export async function GET(request, { params }) {
  const { provider } = await params;
  const jar = await cookies();
  const back = BACK[jar.get(BACK_COOKIE)?.value] ?? BACK.account;
  const query = new URL(request.url).searchParams;
  if (!PROVIDERS[provider] || !query.get("state")) {
    return goTo(back);
  }
  let res;
  try {
    res = await apiFetch(`/connect/${provider}/finish`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      // No code when the user declined on the provider's page (?error=access_denied).
      body: JSON.stringify({ state: query.get("state"), code: query.get("code") }),
    });
  } catch {
    return backWith(back, provider, "failed");
  }
  if (res.status === 401) {
    return goTo(`/signin?next=${encodeURIComponent(back)}`); // the code is spent: connect again after
  }
  const data = await res.json().catch(() => null);
  if (data?.install) {
    return goTo(data.install); // GitHub: pick repositories, then GitHub opens /connect/github again
  }
  jar.delete(BACK_COOKIE);
  if (data?.pending) {
    jar.set(SLACK_COOKIE, data.pending, await cookieOptions(15 * 60));
    return backWith(back, provider, "pick");
  }
  if (res.ok) {
    return backWith(back, provider, "added");
  }
  if (res.status === 409) {
    return backWith(back, provider, "full"); // another account of this kind, past the limit
  }
  return backWith(back, provider, RESULTS.includes(data?.detail) ? data.detail : "failed");
}
