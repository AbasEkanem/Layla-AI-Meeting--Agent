/**
 * Step 2 of Google OAuth: Google redirects back here with `code` + `state`.
 * We verify the state (CSRF), exchange the code for tokens, read the user's
 * profile, enforce the allow-list, and only then mint a session and send the
 * user to the operator console. Any failure lands on /signin with a reason.
 */

import { NextResponse, type NextRequest } from "next/server";
import {
  GOOGLE_TOKEN_ENDPOINT,
  GOOGLE_USERINFO_ENDPOINT,
  OAUTH_STATE_COOKIE,
  getAuthConfig,
  isAllowedEmail,
} from "@/lib/auth-config";
import { encrypt, SESSION_COOKIE, sessionCookieOptions } from "@/lib/session";

type GoogleProfile = {
  sub?: string;
  email?: string;
  email_verified?: boolean;
  name?: string;
  picture?: string;
};

export async function GET(request: NextRequest) {
  const url = request.nextUrl;

  const fail = (reason: string) => {
    const res = NextResponse.redirect(
      new URL(`/signin?error=${reason}`, url.origin)
    );
    res.cookies.delete(OAUTH_STATE_COOKIE);
    return res;
  };

  // Google reports user-side failures (e.g. consent denied) via `error`.
  if (url.searchParams.get("error")) return fail("access_denied");

  const code = url.searchParams.get("code");
  const state = url.searchParams.get("state");
  const expectedState = request.cookies.get(OAUTH_STATE_COOKIE)?.value;

  if (!code || !state || !expectedState || state !== expectedState) {
    return fail("state_mismatch");
  }

  const { clientId, clientSecret, redirectUri } = getAuthConfig();

  // Exchange the authorization code for tokens.
  let accessToken: string;
  try {
    const tokenRes = await fetch(GOOGLE_TOKEN_ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({
        code,
        client_id: clientId,
        client_secret: clientSecret,
        redirect_uri: redirectUri,
        grant_type: "authorization_code",
      }),
    });
    if (!tokenRes.ok) return fail("token_exchange_failed");
    const tokens = (await tokenRes.json()) as { access_token?: string };
    if (!tokens.access_token) return fail("token_exchange_failed");
    accessToken = tokens.access_token;
  } catch {
    return fail("token_exchange_failed");
  }

  // Read the user's profile.
  let profile: GoogleProfile;
  try {
    const userRes = await fetch(GOOGLE_USERINFO_ENDPOINT, {
      headers: { Authorization: `Bearer ${accessToken}` },
    });
    if (!userRes.ok) return fail("userinfo_failed");
    profile = (await userRes.json()) as GoogleProfile;
  } catch {
    return fail("userinfo_failed");
  }

  // Enforce the allow-list. Require a verified email so the address is trustworthy.
  if (!profile.sub || !profile.email || profile.email_verified !== true) {
    return fail("not_allowed");
  }
  if (!isAllowedEmail(profile.email)) {
    return fail("not_allowed");
  }

  // Mint the session and hand off to the console.
  const token = await encrypt({
    userId: profile.sub,
    email: profile.email,
    name: profile.name ?? "",
    picture: profile.picture ?? "",
  });

  const res = NextResponse.redirect(new URL("/operator", url.origin));
  res.cookies.set(SESSION_COOKIE, token, sessionCookieOptions());
  res.cookies.delete(OAUTH_STATE_COOKIE);
  return res;
}
