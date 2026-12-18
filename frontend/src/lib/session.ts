/**
 * Stateless session — a signed JWT in an httpOnly cookie (framework-recommended
 * pattern from Next's authentication guide, using jose).
 *
 * NOTE: this module is server-only in practice (it reads SESSION_SECRET and the
 * cookie store). We do not import the `server-only` package because it is not a
 * dependency here; keep these functions off the client by only importing them
 * from server components, server actions, route handlers and the DAL.
 */

import { cookies } from "next/headers";
import { SignJWT, jwtVerify } from "jose";

export const SESSION_COOKIE = "session";
const SESSION_MAX_AGE = 7 * 24 * 60 * 60; // 7 days, in seconds

// Object-literal type (not `interface`) so it stays assignable to jose's JWTPayload.
export type SessionUser = {
  userId: string;
  email: string;
  name: string;
  picture: string;
};

const secretKey = process.env.SESSION_SECRET;
const encodedKey = new TextEncoder().encode(secretKey);

export async function encrypt(payload: SessionUser): Promise<string> {
  return new SignJWT(payload)
    .setProtectedHeader({ alg: "HS256" })
    .setIssuedAt()
    .setExpirationTime("7d")
    .sign(encodedKey);
}

export async function decrypt(
  token: string | undefined
): Promise<SessionUser | undefined> {
  if (!token) return undefined;
  try {
    const { payload } = await jwtVerify(token, encodedKey, {
      algorithms: ["HS256"],
    });
    const { userId, email, name, picture } = payload as Record<string, unknown>;
    if (typeof userId !== "string" || typeof email !== "string") {
      return undefined;
    }
    return {
      userId,
      email,
      name: typeof name === "string" ? name : "",
      picture: typeof picture === "string" ? picture : "",
    };
  } catch {
    // Invalid or expired token — treat as no session.
    return undefined;
  }
}

/**
 * Shared cookie options. Exported so route handlers can set the cookie directly
 * on a NextResponse (the reliable way to combine Set-Cookie with a redirect),
 * while server actions use the cookie-store helpers below.
 */
export function sessionCookieOptions() {
  return {
    httpOnly: true,
    secure: true, // localhost is a secure context, so this works in dev too
    sameSite: "lax" as const,
    path: "/",
    maxAge: SESSION_MAX_AGE,
  };
}

export async function createSession(user: SessionUser): Promise<void> {
  const token = await encrypt(user);
  const store = await cookies();
  store.set(SESSION_COOKIE, token, sessionCookieOptions());
}

export async function deleteSession(): Promise<void> {
  const store = await cookies();
  store.delete(SESSION_COOKIE);
}
