// POST /welcome/upload?kind=pdf|linkedin — one PDF, passed on to the API as it arrives.
// A route handler rather than a server action: server actions take 1 MB at most, and PDFs are up
// to 20 MB (Cloud Run takes 32 MiB per request). The file is never written here; the API keeps
// only its text. The file's name comes in the X-File-Name header (URL-encoded), not the URL,
// which access logs keep.
import { apiFetch } from "@/lib/api";

const OFFLINE = { detail: "Rumi's server isn't answering. Try again in a minute." };

export async function POST(request) {
  // Only this site's own pages may post here. The session cookie is SameSite=Lax, so other sites'
  // posts don't carry it anyway; this check says so plainly.
  const origin = request.headers.get("origin");
  const host = request.headers.get("x-forwarded-host") ?? request.headers.get("host");
  if (origin && new URL(origin).host !== host) {
    return Response.json({ detail: "Uploads only come from Rumi's own pages." }, { status: 403 });
  }
  const kind = new URL(request.url).searchParams.get("kind") === "linkedin" ? "linkedin" : "pdf";
  let res;
  try {
    res = await apiFetch(`/sources/file?kind=${kind}`, {
      method: "POST",
      body: request.body,
      duplex: "half", // a streamed body: Node's fetch needs this
      signal: request.signal, // stops if the browser leaves; no time limit for a slow connection
      headers: {
        "Content-Type": "application/pdf",
        "X-File-Name": request.headers.get("x-file-name") ?? "document.pdf",
      },
    });
  } catch {
    return Response.json(OFFLINE, { status: 503 });
  }
  const data = await res.json().catch(() => OFFLINE);
  return Response.json(data, { status: res.status });
}
