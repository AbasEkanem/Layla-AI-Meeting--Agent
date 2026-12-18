import styles from "./operator.module.css";

/**
 * A single status pill. Maps every enum value the backend can emit (MiloOverall,
 * Dex/VeraOverall, WorkflowStatus, per-target status, doc sharing) to one of the
 * status-role tones from globals.css. Unknown values fall back to neutral.
 */
const TONE: Record<string, "ok" | "warn" | "bad" | "info" | "neutral"> = {
  // success
  COMPLETE: "ok",
  SENT: "ok",
  sent: "ok",
  done: "ok",
  ready: "info", // composed, awaiting approval
  READY: "info",
  drafted: "info",
  SKIPPED: "neutral",
  rejected: "neutral",
  blocked: "bad",
  external: "warn",
  // in-progress / needs attention
  active: "info",
  waiting: "info",
  PARTIAL: "warn",
  DRAFT: "warn",
  HELD: "warn",
  held: "warn",
  // failure
  FAILED: "bad",
  failed: "bad",
  // ticket priorities (MiloPanel)
  Critical: "bad",
  High: "warn",
  Medium: "info",
  Low: "neutral",
  // doc sharing levels
  restricted: "neutral",
  domain: "info",
  anyone_with_link: "warn",
  pending: "neutral",
};

export default function StatusBadge({ status }: { status: string }) {
  const tone = TONE[status] ?? "neutral";
  return <span className={`${styles.badge} ${styles[`badge_${tone}`]}`}>{status}</span>;
}
