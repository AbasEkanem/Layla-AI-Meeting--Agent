/**
 * Step 1 of Google OAuth: redirect the browser to Google's consent screen.
 * We mint a random `state`, stash it in a short-lived httpOnly cookie, and echo
 * it in the auth URL so the callback can prove the response came from our flow
 * (CSRF protection).
 */

import { NextResponse, type NextRequest } from "next/server";
import {
  GOOGLE_AUTH_ENDPOINT,
  OAUTH_SCOPES,
  OAUTH_STATE_COOKIE,
  getAuthConfig,
} from "@/lib/auth-config";

// Loose sanity check only — Google validates the hint; this just keeps junk
// out of the redirect URL.
const EMAIL_HINT = /^[^\s@]{1,64}@[^\s@]{1,255}$/;

export async function GET(request: NextRequest) {
  const { clientId, redirectUri } = getAuthConfig();
  const state = crypto.randomUUID();

  const params = new URLSearchParams({
    client_id: clientId,
    redirect_uri: redirectUri,
    response_type: "code",
    scope: OAUTH_SCOPES.join(" "),
    state,
    prompt: "select_account",
  });

  const hint = request.nextUrl.searchParams.get("login_hint")?.trim();
  if (hint && hint.length <= 320 && EMAIL_HINT.test(hint)) {
    params.set("login_hint", hint);
  }

  const res = NextResponse.redirect(`${GOOGLE_AUTH_ENDPOINT}?${params.toString()}`);
  res.cookies.set(OAUTH_STATE_COOKIE, state, {
    httpOnly: true,
    secure: true,
    sameSite: "lax",
    path: "/",
    maxAge: 600, // 10 minutes to complete the round-trip
  });
  return res;
}
