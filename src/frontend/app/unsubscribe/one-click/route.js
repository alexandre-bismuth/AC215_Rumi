// POST /unsubscribe/one-click?token=… — the address in the weekly email's List-Unsubscribe header:
// a mail client's "Unsubscribe" button posts here (RFC 8058), with no page and no sign-in. It
// answers an empty 200 whatever the token, as Resend's guide asks. A browser opening the address
// gets the page with the button instead.
import { NextResponse } from "next/server";
import { apiPost } from "@/lib/api";
import { goTo } from "@/lib/connect";

export async function POST(request) {
  const token = new URL(request.url).searchParams.get("token") ?? "";
  try {
    await apiPost("/email/unsubscribe", { token: token.slice(0, 100) });
  } catch {
    return new NextResponse(null, { status: 503 }); // the mail client may try again
  }
  return new NextResponse(null, { status: 200 });
}

export function GET(request) {
  return goTo(`/unsubscribe${new URL(request.url).search}`);
}
