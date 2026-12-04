// /items/<id>/discussion, called by components/home/Discussion.js once the page is shown:
// - GET: the posts about the item and the summary of how people reacted, if written;
// - POST: has Gemini write that summary (the API's `pending`), then answers as GET.
// A route handler, as the chat's: the browser asks after the page, which never waits for it, and
// the browser tests can answer it. The sign-in is added on this server (lib/api.js).
import { apiFetch } from "@/lib/api";
import { checkItemId } from "@/lib/ids";

async function ask(request, params, method) {
  const id = checkItemId((await params).id);
  if (!id) {
    return Response.json({ detail: "No such item" }, { status: 404 });
  }
  try {
    const res = await apiFetch(`/items/${encodeURIComponent(id)}/discussion`, { method, signal: request.signal });
    return Response.json(await res.json(), { status: res.status });
  } catch {
    return Response.json({ detail: "Rumi's server isn't answering" }, { status: 502 });
  }
}

export const GET = (request, { params }) => ask(request, params, "GET");

export async function POST(request, { params }) {
  // Only this site's pages may post here, as for the chat (it spends the platform's Gemini credit).
  const origin = request.headers.get("origin");
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  if (origin && new URL(origin).host !== host) {
    return Response.json({ detail: "Not from this site" }, { status: 403 });
  }
  return ask(request, params, "POST");
}
