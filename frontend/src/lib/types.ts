/**
 * TypeScript mirror of the backend orchestration contracts.
 *
 * These types intentionally match the Python source so the operator console can
 * be wired to the real pipeline later with no reshaping:
 *   - orchestration/contracts.py  (subagent response_format models)
 *   - orchestration/state.py      (LaylaState enums + row types)
 *   - orchestration/routing.py    (status enums + dispatch decision)
 *
 * The FastAPI serving layer (server.py) emits SSE frames of these exact shapes,
 * which the operator console's /api/operator/run proxy pipes to the browser.
 */

// -- Status enums (state.py) --------------------------------------------------
export type MiloOverall = "COMPLETE" | "PARTIAL" | "HELD" | "FAILED";
export type DexOverall = "SENT" | "DRAFT" | "FAILED";
export type VeraOverall = "SENT" | "PARTIAL" | "FAILED";
export type WorkflowStatus = "COMPLETE" | "PARTIAL" | "FAILED";
export type DocSharing = "restricted" | "domain" | "anyone_with_link";
export type Priority = "Critical" | "High" | "Medium" | "Low";

// -- Ivy: action items + doc (contracts.py IvyResult) -------------------------
export type ActionItem = {
  item_id: string;
  task: string;
  owner_claim?: string | null; // UNTRUSTED spoken name, resolved downstream
  priority_signal?: string | null;
  deadline_claim?: string | null;
  source_segment_ids: string[];
};

// -- Milo: tickets (contracts.py TicketSummaryOut) ----------------------------
export type Ticket = {
  key: string;
  url: string;
  summary: string;
  assignee_email?: string | null;
  priority?: Priority | null;
  priority_signal?: string | null;
};

export type TicketSummary = {
  project_key: string;
  board_url: string;
  tickets: Ticket[];
  unassigned_count: number;
  status: MiloOverall;
};

// -- Fan-out: Dex / Vera (contracts.py PerTargetOut / Dex/VeraResult) ---------
export type PerTarget = {
  target: string;
  status: "sent" | "failed";
  url?: string | null;
  error?: string | null;
};

export type DexResult = {
  overall: DexOverall;
  per_target: PerTarget[];
};

export type VeraResult = {
  overall: VeraOverall;
  per_target: PerTarget[];
};

// -- Pipeline steps (graph edges: capture → ivy → resolve → milo → dispatch →
//    dex ∥ vera → close) -----------------------------------------------------
export type StepId =
  | "capture"
  | "ivy"
  | "resolve"
  | "milo"
  | "dispatch"
  | "fanout"
  | "close";

export type StepStatus =
  | "pending"
  | "active"
  | "waiting"
  | "done"
  | "held"
  | "failed";
// `waiting` is a long passive hold — e.g. "capture paused, waiting for the live
// meeting to finish", resumed automatically by a backend poller, NOT the operator.
// It is distinct from `held` (a step that could not proceed). `held` is now only
// used for the capture interrupt; the dispatch step is automatic and never holds.

export type StepState = {
  id: StepId;
  label: string;
  status: StepStatus;
  detail?: string;
};

// -- SSE event envelope (mirrors the sse-starlette path the backend uses) ------
export type RunEvent =
  | { type: "step"; step: StepId; status: StepStatus; detail?: string }
  | {
      type: "ivy";
      doc_url: string;
      doc_sharing: DocSharing;
      action_items: ActionItem[];
    }
  | { type: "milo"; ticket_summary: TicketSummary; milo_overall: MiloOverall }
  // Emitted on a LIVE standup: the Attendee bot is in the meeting and the run is
  // parked at the capture interrupt, resumed automatically by the backend poller.
  // The start SSE ends after this; the console then polls GET /status.
  | { type: "capture_waiting"; bot_id?: string | null }
  | { type: "dex"; result: DexResult }
  | { type: "vera"; result: VeraResult }
  | { type: "report"; report: string; workflow_status: WorkflowStatus }
  | { type: "done"; workflow_status: WorkflowStatus }
  | { type: "error"; message: string };

// -- Status snapshot (server.py GET /status) ----------------------------------
// Polled by the console while a live-standup run is parked at the capture
// interrupt and the background poller is driving it headlessly (no live SSE).
// Mirrors server.py::_status_from_snapshot. There is no approval gate anymore, so
// `awaiting_approval` can no longer occur.
export type RunPhase = "capture_waiting" | "running" | "done";

export type StatusResponse = {
  phase: RunPhase;
  current_step: string | null;
  workflow_status: WorkflowStatus | null;
  doc_url: string | null;
  doc_sharing: DocSharing;
  action_items: ActionItem[];
  ticket_summary: TicketSummary | null;
  milo_overall: MiloOverall | null;
  dex_status: DexResult | null;
  vera_status: VeraResult | null;
  report: string;
};

// -- Transcript history (server.py GET /runs + GET /transcript) ---------------
// GET /runs lists past threads from the checkpointer for the sidebar; GET
// /transcript returns one run's diarized transcript for the panel.
export type RunSummary = {
  thread_id: string;
  title: string;
  created_at: string;
  phase: RunPhase;
  workflow_status: WorkflowStatus | null;
  transcript_chars: number;
  has_transcript: boolean;
};

export type TranscriptSegment = {
  segment_id?: string;
  speaker_label?: string;
  start_ms?: number;
  end_ms?: number;
  text?: string;
};

export type TranscriptResponse = {
  thread_id: string;
  title?: string;
  text: string;
  segments: TranscriptSegment[];
  source: string | null;
  confidence: number | null;
};

// -- Chat with the meeting (server.py POST /chat) -----------------------------
// A separate SSE contract from RunEvent: the AGENTIC-chat endpoint streams an
// optional `tool` frame (when Layla starts a tool call — search_transcript /
// web_search / current_datetime), then `token` deltas of her answer, then
// `done` — or a terminal `error`. Raw tool output (transcript passages, web
// snippets) is NEVER streamed; only the assistant's own text arrives as tokens.
// MeetingChat.tsx reuses Console's frame reader loop to consume these.
export type ChatRole = "user" | "assistant";

export type ChatMessage = {
  role: ChatRole;
  content: string;
};

export type ChatEvent =
  | { type: "tool"; name: string }
  | { type: "token"; text: string }
  | { type: "done" }
  | { type: "error"; message: string };
