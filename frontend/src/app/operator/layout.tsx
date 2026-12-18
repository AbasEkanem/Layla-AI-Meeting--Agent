import { verifySession } from "@/lib/dal";

/**
 * Auth gate only — verifySession() redirects to /signin when there's no valid
 * session or the email is revoked. All chrome (sidebar, header, theme toggle,
 * sign-out) lives in Shell.tsx so nothing is duplicated here.
 */
export default async function OperatorLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  await verifySession();
  return <>{children}</>;
}
