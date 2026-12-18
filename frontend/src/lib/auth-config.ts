/**
 * Google OAuth 2.0 configuration and the email allow-list.
 *
 * All secrets come from the environment (see .env.example) — nothing here is
 * committed. `getAuthConfig()` fails loud if the client credentials are missing
 * so a misconfigured deploy can never silently fall back to an open door.
 */

export const GOOGLE_AUTH_ENDPOINT =
  "https://accounts.google.com/o/oauth2/v2/auth";
export const GOOGLE_TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token";
export const GOOGLE_USERINFO_ENDPOINT =
  "https://openidconnect.googleapis.com/v1/userinfo";

export const OAUTH_SCOPES = ["openid", "email", "profile"];

/** Short-lived cookie holding the CSRF `state` value between login and callback. */
export const OAUTH_STATE_COOKIE = "oauth_state";

export type AuthConfig = {
  clientId: string;
  clientSecret: string;
  redirectUri: string;
};

export function getAuthConfig(): AuthConfig {
  const clientId = process.env.GOOGLE_CLIENT_ID;
  const clientSecret = process.env.GOOGLE_CLIENT_SECRET;
  const redirectUri =
    process.env.GOOGLE_REDIRECT_URI ??
    "http://localhost:3000/api/auth/google/callback";

  if (!clientId || !clientSecret) {
    throw new Error(
      "Google OAuth is not configured: set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env.local"
    );
  }

  return { clientId, clientSecret, redirectUri };
}

/**
 * Allow-list check — fails closed. An empty or unset ALLOWED_EMAILS denies
 * everyone. Entries are comma-separated; an entry beginning with "@" matches a
 * whole domain (e.g. "@acme.com"), otherwise it is an exact address match.
 * A lone "*" entry is an explicit opt-in that allows any (verified) Google
 * account — the callback still requires `email_verified`.
 */
export function isAllowedEmail(email: string | null | undefined): boolean {
  if (!email) return false;

  const entries = (process.env.ALLOWED_EMAILS ?? "")
    .split(",")
    .map((s) => s.trim().toLowerCase())
    .filter(Boolean);

  if (entries.length === 0) return false;
  if (entries.includes("*")) return true;

  const normalized = email.trim().toLowerCase();
  const domain = normalized.includes("@") ? normalized.split("@")[1] : "";

  return entries.some((entry) =>
    entry.startsWith("@") ? domain === entry.slice(1) : normalized === entry
  );
}

