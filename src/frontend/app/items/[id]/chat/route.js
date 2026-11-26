// POST /items/<id>/chat: a question to the paper's chat, answered as a stream of NDJSON events
// (src/api/chat.py). A route handler rather than a server action: an action returns its result
// once, when it ends, and the answer must reach the browser as it is written. It passes the API's
// stream on as it comes, with the user's sign-in added on this server (lib/api.js), as actions do.
import { apiFetch } from "@/lib/api";

export async function POST(request, { params }) {
  // Only this site's pages may post here. Server actions check this themselves; route handlers
  // don't. (The session cookie is SameSite=Lax, so another site's post wouldn't carry it anyway.)
  const origin = request.headers.get("origin");
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  if (origin && new URL(origin).host !== host) {
    return Response.json({ detail: "Not from this site" }, { status: 403 });
  }

  const { id } = await params;
  let answer;
  try {
    answer = await apiFetch(`/chat/${decodeURIComponent(id)}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: await request.text(),
      signal: request.signal, // Stop in the browser closes this call too, which stops Gemini
    });
  } catch {
    return Response.json({ detail: "Rumi's server isn't answering" }, { status: 502 });
  }
  // no-transform: Next.js must not compress the stream, which would hold it back.
  return new Response(answer.body, {
    status: answer.status,
    headers: {
      "Content-Type": answer.headers.get("content-type") ?? "application/json",
      "Cache-Control": "no-cache, no-transform",
    },
  });
}
