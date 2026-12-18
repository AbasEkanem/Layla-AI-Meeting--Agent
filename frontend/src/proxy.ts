/**
 * Optimistic auth redirects (Next 16 Proxy — formerly Middleware).
 *
 * This only reads the session cookie to pre-filter navigation: signed-out users
 * are bounced off /operator, signed-in users are bounced off /signin. It is NOT
 * the real gate — the operator layout re-runs verifySession() (which also
 * re-checks the allow-list) close to the data. Keep this cookie-only and fast.
 */

import { NextResponse, type NextRequest } from "next/server";
import { decrypt, SESSION_COOKIE } from "@/lib/session";

export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;
  const isProtected = pathname.startsWith("/operator");
  const isAuthPage = pathname === "/signin";

  const token = request.cookies.get(SESSION_COOKIE)?.value;
  const session = await decrypt(token);

  if (isProtected && !session) {
    return NextResponse.redirect(new URL("/signin", request.nextUrl));
  }
  if (isAuthPage && session) {
    return NextResponse.redirect(new URL("/operator", request.nextUrl));
  }

  return NextResponse.next();
}

export const config = {
  // Run on everything except API routes, Next internals and static assets.
  matcher: [
    "/((?!api|_next/static|_next/image|favicon.ico|.*\\.png$|.*\\.jpg$|.*\\.svg$).*)",
  ],
};
