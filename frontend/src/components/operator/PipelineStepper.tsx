import type { StepState, StepStatus } from "@/lib/types";
import styles from "./operator.module.css";

const DOT_CLASS: Record<StepStatus, string> = {
  pending: styles.dotPending,
  active: styles.dotActive,
  waiting: styles.dotWaiting,
  done: styles.dotDone,
  held: styles.dotHeld,
  failed: styles.dotFailed,
};

/** The graph as a vertical rail: capture → ivy → resolve → milo → dispatch →
 *  compose → approval → deliver → close, each dot colored by live status. */
export default function PipelineStepper({ steps }: { steps: StepState[] }) {
  return (
    <ol className={styles.stepper} aria-label="Pipeline progress">
      {steps.map((step) => {
        const idle = step.status === "pending";
        return (
          <li key={step.id} className={styles.step}>
            <div className={styles.dotWrap}>
              <span className={`${styles.dot} ${DOT_CLASS[step.status]}`} />
              <span className={styles.line} />
            </div>
            <div>
              <div
                className={`${styles.stepLabel} ${idle ? styles.stepIdle : ""}`}
              >
                {step.label}
              </div>
              {step.detail && <div className={styles.stepDetail}>{step.detail}</div>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
