/**
 * Data Access Layer — the single place route segments and server components ask
 * "who is this, and are they allowed in?". `verifySession()` redirects to the
 * sign-in page when there is no valid session; it also re-checks the allow-list
 * so a revoked email can't keep using an old cookie. This is the real gate — the
 * proxy only does an optimistic pre-filter.
 *
 * Server-only: only import this from server components, layouts, server actions
 * and route handlers (never a client component).
 */

import { cache } from "react";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { decrypt, SESSION_COOKIE, type SessionUser } from "@/lib/session";
import { isAllowedEmail } from "@/lib/auth-config";

export const verifySession = cache(
  async (): Promise<{ isAuth: true; user: SessionUser }> => {
    const token = (await cookies()).get(SESSION_COOKIE)?.value;
    const user = await decrypt(token);

    if (!user) {
      redirect("/signin");
    }
    if (!isAllowedEmail(user.email)) {
      redirect("/signin?error=not_allowed");
    }

    return { isAuth: true, user };
  }
);

/** Non-redirecting read of the current user, for optional UI. */
export const getUser = cache(async (): Promise<SessionUser | null> => {
  const token = (await cookies()).get(SESSION_COOKIE)?.value;
  const user = await decrypt(token);
  if (!user || !isAllowedEmail(user.email)) return null;
  return user;
});
