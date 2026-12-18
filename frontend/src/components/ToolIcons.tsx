import type { ReactNode } from "react";
import styles from "./operator/chat.module.css";

/**
 * Marquee tool icons — the 6 integrations shown on the empty-chat hero:
 *
 * 1. Deepgram: White "D" mark with transparent background (adapts to theme)
 * 2. Jira: Official blue brand mark (kept as is)
 * 3. Tavily: White 3-arrow mark with transparent background (adapts to theme)
 * 4. Google Calendar: Official calendar card (kept as is)
 * 5. Gmail: Colorful Google "M" mark with transparent background (from last upload)
 * 6. Slack: Colorful 4-shapes mark with transparent background
 *
 * All icons share identical 26x26 content sizing in a 28x28 container.
 */

const IMG = {
  width: 26,
  height: 26,
  style: { objectFit: "contain" as const },
} as const;

export const tools: { name: string; icon: ReactNode }[] = [
  /* ── Deepgram ── transparent white mark ─────────────────────────── */
  {
    name: "Deepgram",
    icon: (
      <img
        src="/icons/deepgram.png"
        alt="Deepgram"
        className={styles.monochromeIcon}
        {...IMG}
      />
    ),
  },

  /* ── Jira ── kept as is ─────────────────────────────────────────── */
  {
    name: "Jira",
    icon: (
      <svg width={26} height={26} viewBox="0 0 24 24" fill="#0052CC">
        <path d="M11.571 11.513H0a5.218 5.218 0 0 0 5.232 5.215h2.13v2.057A5.215 5.215 0 0 0 12.575 24V12.518a1.005 1.005 0 0 0-1.005-1.005zm5.723-5.756H5.736a5.215 5.215 0 0 0 5.215 5.214h2.129v2.058a5.218 5.218 0 0 0 5.215 5.214V6.758a1.001 1.001 0 0 0-1.001-1.001zM23.013 0H11.455a5.215 5.215 0 0 0 5.215 5.215h2.129v2.057A5.215 5.215 0 0 0 24 12.483V1.005A1.001 1.001 0 0 0 23.013 0Z" />
      </svg>
    ),
  },

  /* ── Tavily ── transparent white 3-arrow mark ───────────────────── */
  {
    name: "Tavily",
    icon: (
      <img
        src="/icons/tavily.png"
        alt="Tavily"
        className={styles.monochromeIcon}
        {...IMG}
      />
    ),
  },

  /* ── Google Calendar ── kept as is ───────────────────────────────── */
  {
    name: "Google Calendar",
    icon: <img src="/icons/google-calendar.png" alt="Google Calendar" {...IMG} />,
  },

  /* ── Gmail ── transparent M mark from last upload ────────────────── */
  {
    name: "Gmail",
    icon: <img src="/icons/gmail.png" alt="Gmail" {...IMG} />,
  },

  /* ── Slack ── transparent 4-color mark ───────────────────────────── */
  {
    name: "Slack",
    icon: <img src="/icons/slack.png" alt="Slack" {...IMG} />,
  },
];
