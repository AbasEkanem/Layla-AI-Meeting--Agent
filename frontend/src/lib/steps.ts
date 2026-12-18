/**
 * Pipeline step metadata for the operator console.
 *
 * These two constants are real UI data (the stepper's labels and order). The
 * order mirrors the graph edges: capture → ivy → resolve → milo → dispatch →
 * dex ∥ vera (folded into one "fanout" step: compose only) → approval → deliver →
 * close. Nothing is sent until the operator approves each item at "approval".
 */

import type { StepId } from "./types";

export const STEP_LABELS: Record<StepId, string> = {
  capture: "Capture",
  ivy: "Recap & action items",
  resolve: "Resolve owners",
  milo: "File tickets",
  dispatch: "Dispatch",
  fanout: "Draft email & Slack",
  approval: "Your approval",
  deliver: "Send approved",
  close: "Report & memory",
};

export const STEP_ORDER: StepId[] = [
  "capture",
  "ivy",
  "resolve",
  "milo",
  "dispatch",
  "fanout",
  "approval",
  "deliver",
  "close",
];
