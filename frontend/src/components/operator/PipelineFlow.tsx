"use client";

import type { StepId, StepState, StepStatus } from "@/lib/types";
import styles from "./operator.module.css";

interface StageMeta {
  id: StepId;
  label: string;
  sub: string;
  agent: string;
  icon: (active: boolean) => React.ReactNode;
}

const STAGES: StageMeta[] = [
  {
    id: "capture",
    label: "Capture",
    sub: "Calendar & Meet",
    agent: "Bot",
    icon: (a) => (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z" />
        <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
        <line x1="12" x2="12" y1="19" y2="22" />
      </svg>
    ),
  },
  {
    id: "ivy",
    label: "Recap & Actions",
    sub: "Doc & Items",
    agent: "Ivy",
    icon: () => (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
        <polyline points="14 2 14 8 20 8" />
        <line x1="16" x2="8" y1="13" y2="13" />
        <line x1="16" x2="8" y1="17" y2="17" />
        <polyline points="10 9 9 9 8 9" />
      </svg>
    ),
  },
  {
    id: "resolve",
    label: "Resolve Owners",
    sub: "Identity & Roles",
    agent: "Core",
    icon: () => (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2" />
        <circle cx="9" cy="7" r="4" />
        <polyline points="16 11 18 13 22 9" />
      </svg>
    ),
  },
  {
    id: "milo",
    label: "File Tickets",
    sub: "Jira Backlog",
    agent: "Milo",
    icon: () => (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <rect width="18" height="18" x="3" y="3" rx="2" />
        <path d="M7 7h10M7 12h10M7 17h6" />
      </svg>
    ),
  },
  {
    id: "dispatch",
    label: "Dispatch",
    sub: "Pre-checks",
    agent: "Core",
    icon: () => (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z" />
        <path d="m9 12 2 2 4-4" />
      </svg>
    ),
  },
  {
    id: "fanout",
    label: "Compose",
    sub: "Drafts only",
    agent: "Dex & Vera",
    icon: () => (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <line x1="22" x2="11" y1="2" y2="13" />
        <polygon points="22 2 15 22 11 13 2 9 22 2" />
      </svg>
    ),
  },
  {
    id: "approval",
    label: "Your Approval",
    sub: "Each email & post",
    agent: "You",
    icon: () => (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M9 11l3 3L22 4" />
        <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
      </svg>
    ),
  },
  {
    id: "deliver",
    label: "Send",
    sub: "Approved only",
    agent: "Core",
    icon: () => (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <line x1="22" x2="11" y1="2" y2="13" />
        <polygon points="22 2 15 22 11 13 2 9 22 2" />
      </svg>
    ),
  },
  {
    id: "close",
    label: "Close & Memory",
    sub: "Final Report",
    agent: "System",
    icon: () => (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="12" cy="12" r="10" />
        <polyline points="12 6 12 12 14 14" />
      </svg>
    ),
  },
];

const STATUS_TEXT: Record<StepStatus, string> = {
  pending: "Pending",
  active: "In progress…",
  waiting: "Waiting",
  done: "Completed",
  held: "Held",
  failed: "Failed",
};

export default function PipelineFlow({
  steps,
  onSelectStep,
}: {
  steps: StepState[];
  onSelectStep?: (id: StepId) => void;
}) {
  const stepMap = new Map(steps.map((s) => [s.id, s]));

  // Count progress
  const doneCount = steps.filter((s) => s.status === "done").length;
  const isAnyActive = steps.some((s) => s.status === "active" || s.status === "held");
  const percent = Math.round((doneCount / steps.length) * 100);

  return (
    <div className={styles.flowContainer} aria-label="Pipeline workflow flow">
      {/* Flow Header */}
      <div className={styles.flowHeader}>
        <div className={styles.flowTitleGroup}>
          <div className={styles.flowBadge}>
            <span className={isAnyActive ? styles.flowBadgePulse : styles.flowBadgeDot} />
            DAG Execution Flow
          </div>
          <span className={styles.flowTitleText}>
            Operator Pipeline Graph
          </span>
        </div>
        <div className={styles.flowProgress}>
          <span className={styles.flowProgressText}>
            {doneCount} of {steps.length} stages complete ({percent}%)
          </span>
          <div className={styles.flowProgressBar}>
            <div
              className={styles.flowProgressBarFill}
              style={{ width: `${percent}%` }}
            />
          </div>
        </div>
      </div>

      {/* Nodes track */}
      <div className={styles.flowTrack}>
        {STAGES.map((stage, idx) => {
          const step = stepMap.get(stage.id);
          const status = step?.status ?? "pending";
          const isActive = status === "active";
          const isDone = status === "done";
          const isHeld = status === "held";
          const isFailed = status === "failed";
          const isWaiting = status === "waiting";
          const isLast = idx === STAGES.length - 1;

          return (
            <div key={stage.id} className={styles.flowNodeWrapper}>
              <div
                className={`
                  ${styles.flowNode}
                  ${isActive ? styles.flowNodeActive : ""}
                  ${isDone ? styles.flowNodeDone : ""}
                  ${isHeld ? styles.flowNodeHeld : ""}
                  ${isFailed ? styles.flowNodeFailed : ""}
                  ${isWaiting ? styles.flowNodeWaiting : ""}
                `}
                onClick={() => onSelectStep?.(stage.id)}
                role="button"
                tabIndex={0}
                title={`${stage.label} — ${STATUS_TEXT[status]}`}
              >
                {/* Stage number / agent badge */}
                <div className={styles.flowNodeTop}>
                  <span className={styles.flowAgentBadge}>{stage.agent}</span>
                  <span
                    className={`
                      ${styles.flowStatusDot}
                      ${styles[`flowStatusDot_${status}`]}
                    `}
                  />
                </div>

                {/* Icon */}
                <div className={styles.flowNodeIcon}>
                  {stage.icon(isActive)}
                </div>

                {/* Label and Subtitle */}
                <div className={styles.flowNodeContent}>
                  <div className={styles.flowNodeTitle}>{stage.label}</div>
                  <div className={styles.flowNodeSub}>{stage.sub}</div>
                </div>

                {/* Status pill */}
                <div
                  className={`
                    ${styles.flowNodeStatusPill}
                    ${styles[`flowPill_${status}`]}
                  `}
                >
                  {STATUS_TEXT[status]}
                </div>
              </div>

              {/* Connector Arrow to next node */}
              {!isLast && (
                <div
                  className={`
                    ${styles.flowConnector}
                    ${isDone ? styles.flowConnectorDone : ""}
                    ${isActive ? styles.flowConnectorActive : ""}
                  `}
                >
                  <div className={styles.flowConnectorLine} />
                  <svg
                    className={styles.flowConnectorArrow}
                    width="12"
                    height="12"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="2.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <polyline points="9 18 15 12 9 6" />
                  </svg>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
