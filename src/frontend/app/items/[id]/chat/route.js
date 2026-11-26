// /items/<id>/chat, the paper's chat, called by components/chat/ in the browser:
// - GET: both conversations and what the chat needs to show them (GET /chat/<id> of the API);
// - POST: a question, answered as a stream of NDJSON events (src/api/chat.py).
// Route handlers rather than server actions: an action returns its result once, when it ends, and
// the answer must reach the browser as it is written. The sign-in is added on this server
// (lib/api.js), as for actions, and the API's stream is passed on as it comes.
import { apiGet, apiStream } from "@/lib/api";
import { checkItemId } from "@/lib/ids";

// The API path of this paper's chat, or null if the URL's id isn't a paper's (lib/ids.js).
async function chatPath(params) {
  const id = checkItemId((await params).id);
  return id && `/chat/${encodeURIComponent(id)}`;
}
const unknown = () => Response.json({ detail: "No such paper" }, { status: 404 });

export async function GET(request, { params }) {
  const path = await chatPath(params);
  if (!path) {
    return unknown();
  }
  const { status, data } = await apiGet(path);
  return Response.json(data ?? {}, { status: status || 502 }); // 0: the API can't be reached
}

export async function POST(request, { params }) {
  // Only this site's pages may post here. Server actions check this themselves; route handlers
  // don't. (The session cookie is SameSite=Lax, so another site's post wouldn't carry it anyway.)
  const origin = request.headers.get("origin");
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  if (origin && new URL(origin).host !== host) {
    return Response.json({ detail: "Not from this site" }, { status: 403 });
  }

  const path = await chatPath(params);
  if (!path) {
    return unknown();
  }
  let answer;
  try {
    // request.signal: Stop in the browser closes this call too, which stops Gemini.
    const question = await request.json().catch(() => ({})); // the API refuses a bad one (422)
    answer = await apiStream(path, question, {
      signal: request.signal,
    });
  } catch (error) {
    const status = error.name === "AbortError" ? 499 : 502; // the reader left, or no API
    return Response.json({ detail: "Rumi's server isn't answering" }, { status });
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
