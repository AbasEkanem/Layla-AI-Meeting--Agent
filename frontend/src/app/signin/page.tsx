import Image from "next/image";
import GoogleIcon from "@/components/GoogleIcon";
import styles from "./signin.module.css";

const ERRORS: Record<string, string> = {
  not_allowed:
    "That Google account isn't on the access list for this workspace. Ask an admin to add your email.",
  state_mismatch:
    "Your sign-in link expired or didn't match. Please try signing in again.",
  token_exchange_failed:
    "Google sign-in couldn't be completed. Please try again.",
  userinfo_failed: "We couldn't read your Google profile. Please try again.",
  access_denied: "Sign-in was cancelled.",
};

export default async function SignInPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string }>;
}) {
  const { error } = await searchParams;
  const message = error
    ? ERRORS[error] ?? "Something went wrong. Please try again."
    : null;

  return (
    <main className={styles.wrap}>
      <div className={styles.card}>
        <div className={styles.logoTile}>
          <Image
            src="/neural-logo.png"
            alt="Layla"
            width={44}
            height={44}
            priority
          />
        </div>

        <h1 className={styles.title}>
          Welcome to <span className={styles.titleAccent}>Layla</span>
        </h1>
        <p className={styles.sub}>Meeting Intelligence Operator</p>

        {message && (
          <p className={styles.error} role="alert">
            {message}
          </p>
        )}

        <a href="/api/auth/google/login" className={styles.googleBtn}>
          <GoogleIcon size={18} />
          <span>Continue with Google</span>
        </a>

        <div className={styles.divider} role="separator">
          <span>OR</span>
        </div>

        {/* A plain GET form: the address is passed to Google as a sign-in hint
            so the account chooser opens pre-filled. Google still does the auth. */}
        <form
          action="/api/auth/google/login"
          method="get"
          className={styles.emailForm}
        >
          <input
            className={styles.emailInput}
            type="email"
            name="login_hint"
            inputMode="email"
            autoComplete="email"
            placeholder="Enter your email address"
            aria-label="Email address"
            required
          />
          <button type="submit" className={styles.emailBtn}>
            <span>Continue with Email</span>
            <svg
              width="15"
              height="15"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <path d="M5 12h14M13 6l6 6-6 6" />
            </svg>
          </button>
        </form>

        <p className={styles.secure}>
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
            <path d="m9 12 2 2 4-4" />
          </svg>
          <span>Secured with Google OAuth 2.0 sign-in.</span>
        </p>
      </div>
    </main>
  );
}
