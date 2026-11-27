// GET /connect/github|notion|slack?from=welcome|account — starts connecting an account: asks the
// API for the provider's page (with a `state` the API sealed for this user), remembers which Rumi
// page to come back to, and sends the browser there. A link, not a button's fetch: the browser
// itself goes to the provider. GitHub opens it again after the app is installed (its setup URL),
// with no `from`: the page remembered at the start is used.
import { cookies } from "next/headers";
import { apiFetch } from "@/lib/api";
import { BACK, BACK_COOKIE, PROVIDERS, backWith, cookieOptions, goTo } from "@/lib/connect";

export async function GET(request, { params }) {
  const { provider } = await params;
  const jar = await cookies();
  const from = new URL(request.url).searchParams.get("from");
  if (BACK[from]) {
    jar.set(BACK_COOKIE, from, await cookieOptions(30 * 60)); // long enough to install GitHub's app
  }
  const back = BACK[from] ?? BACK[jar.get(BACK_COOKIE)?.value] ?? BACK.account;
  if (!PROVIDERS[provider]) {
    return goTo(back);
  }
  let res;
  try {
    res = await apiFetch(`/connect/${provider}`, { method: "POST" });
  } catch {
    return backWith(back, provider, "failed");
  }
  if (res.status === 401) {
    return goTo(`/signin?next=${encodeURIComponent(`/connect/${provider}?from=${from ?? "account"}`)}`);
  }
  if (res.status === 404) {
    return goTo(back); // its app isn't set up: the page doesn't offer it either
  }
  if (res.status === 409) {
    return backWith(back, provider, "full");
  }
  const data = await res.json().catch(() => null);
  return data?.url ? goTo(data.url) : backWith(back, provider, "failed");
}
