// Connecting GitHub, Notion and Slack (OAuth): what app/connect/'s routes, the sources pages and
// their server actions share. The API runs the flow (src/api/connect.py); the frontend only
// passes the browser between the provider and the API, and keeps two short-lived cookies.
import { cookies, headers } from "next/headers";
import { apiFetch, apiGet } from "@/lib/api";

// Without a prototype, so a name from the URL like "__proto__" or "constructor" finds nothing.
const lookup = (entries) => Object.freeze(Object.assign(Object.create(null), entries));

export const PROVIDERS = lookup({ github: "GitHub", notion: "Notion", slack: "Slack" });

// The Rumi page to come back to: onboarding's step 1, or the account's sources page. Only these
// two, by name, so no link can send the browser elsewhere.
export const BACK = lookup({ welcome: "/welcome", account: "/account/sources" });
export const BACK_COOKIE = "rumi_connect_back";

// Slack's token, sealed by the API (only it can open it), from Slack's callback to the user's
// pick of channels: 15 minutes, as the API allows.
export const SLACK_COOKIE = "rumi_slack_pick";

// Options for both cookies: unreadable by the page's JavaScript, sent only to this site.
export async function cookieOptions(maxAge) {
  const secure = (await headers()).get("x-forwarded-proto") === "https"; // Cloud Run, not localhost
  return { httpOnly: true, secure, sameSite: "lax", path: "/", maxAge };
}

// A redirect with a relative Location: the browser resolves it against the page it is on,
// whatever address the server itself was reached at (Cloud Run's).
export function goTo(location) {
  return new Response(null, { status: 303, headers: { Location: location } });
}

// The back page with the outcome, for the sources editor to show: e.g. /welcome?connect=github&result=added.
export function backWith(back, provider, result) {
  return goTo(`${back}?${new URLSearchParams({ connect: provider, result })}`);
}

// What a sources page needs to offer connections: the providers set up on the API, the outcome of
// a connection that just came back (?connect=github&result=added), and, after Slack's callback,
// the channels to pick from (or why there are none).
export async function connectState(searchParams) {
  const [providers, query] = await Promise.all([apiGet("/connect"), searchParams]);
  const provider = PROVIDERS[query.connect] ? query.connect : null;
  const outcome = provider && typeof query.result === "string" ? { provider, result: query.result } : null;
  let slack = null;
  if (outcome?.provider === "slack" && outcome.result === "pick") {
    slack = await slackChannels((await cookies()).get(SLACK_COOKIE)?.value);
  }
  return { providers: providers.data ?? [], outcome, slack };
}

async function slackChannels(pending) {
  if (!pending) {
    return { error: "That took too long. Connect Slack again." };
  }
  try {
    const res = await apiFetch("/connect/slack/channels", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pending }),
    });
    const data = await res.json();
    return res.ok ? { channels: data } : { error: typeof data.detail === "string" ? data.detail : "Connect Slack again." };
  } catch {
    return { error: "Rumi's server isn't answering. Connect Slack again in a minute." };
  }
}
