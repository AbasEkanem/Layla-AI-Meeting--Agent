"use client";

import { useCallback, useEffect, useState } from "react";
import type {
  ActionItem,
  ApprovalRequest,
  DexResult,
  DocSharing,
  MiloOverall,
  RunEvent,
  StatusResponse,
  StepId,
  StepState,
  StepStatus,
  TicketSummary,
  VeraResult,
  WorkflowStatus,
} from "@/lib/types";
import { STEP_LABELS, STEP_ORDER } from "@/lib/steps";
import PipelineStepper from "./PipelineStepper";
import PipelineFlow from "./PipelineFlow";
import ResultsPanels from "./ResultsPanels";
import ApprovalPanel from "./ApprovalPanel";
import StatusBadge from "./StatusBadge";
import styles from "./operator.module.css";

type Phase =
  | "idle"
  | "running"
  | "capturing" // parked at capture: the bot is IN the meeting (live, End-callable)
  | "processing" // capture done; the pipeline is drafting/ticketing (NOT in-meeting)
  | "approval" // paused: the operator approves each email / Slack message
  | "done"
  | "error";
type IvyData = {
  doc_url: string;
  doc_sharing: DocSharing;
  action_items: ActionItem[];
};
type MiloData = { ticket_summary: TicketSummary; milo_overall: MiloOverall };
type ReportData = { report: string; workflow_status: WorkflowStatus };

const freshSteps = (): StepState[] =>
  STEP_ORDER.map((id) => ({ id, label: STEP_LABELS[id], status: "pending" }));

// Backend `current_step` (graph node) → the console's StepId, for deriving the
// stepper from a /status snapshot while the poller drives the run headlessly.
const CURRENT_TO_STEP: Record<string, StepId> = {
  load_context: "capture",
  capture: "capture",
  ivy: "ivy",
  resolve: "resolve",
  milo: "milo",
  dispatch: "dispatch",
  prepare_outbox: "approval",
  approval: "approval",
  deliver: "deliver",
  close: "close",
};

/** Steps with everything before `reached` done, `reached` at `status`, rest pending. */
function stepsUpTo(reached: StepId, status: StepStatus): StepState[] {
  const ri = STEP_ORDER.indexOf(reached);
  return STEP_ORDER.map((id, i) => ({
    id,
    label: STEP_LABELS[id],
    status: i < ri ? "done" : i === ri ? status : "pending",
  }));
}

const allDone = (): StepState[] =>
  STEP_ORDER.map((id) => ({ id, label: STEP_LABELS[id], status: "done" as StepStatus }));

export default function Console() {
  const [phase, setPhase] = useState<Phase>("idle");
  const [steps, setSteps] = useState<StepState[]>(freshSteps);
  const [ivy, setIvy] = useState<IvyData | null>(null);
  const [milo, setMilo] = useState<MiloData | null>(null);
  const [dex, setDex] = useState<DexResult | null>(null);
  const [vera, setVera] = useState<VeraResult | null>(null);
  const [report, setReport] = useState<ReportData | null>(null);
  const [error, setError] = useState<string | null>(null);
  // A pasted Google Meet link turns the demo Run into a REAL standup join.
  const [standupUrl, setStandupUrl] = useState("");
  // "End call" (bot leave) request in flight — stays true until the pipeline
  // has visibly advanced past capture (applyStatus clears it on phase change).
  const [ending, setEnding] = useState(false);
  // When true, the status poller runs at a fast interval (2 s) so that the
  // pipeline advancement is picked up quickly after an End Call.
  const [fastPoll, setFastPoll] = useState(false);
  // The approval pause: every outgoing item, nothing sent yet.
  const [approval, setApproval] = useState<ApprovalRequest | null>(null);
  const [submitting, setSubmitting] = useState(false);

  // Fold one server event into local state. Same shapes the real graph emits.
  const applyEvent = useCallback((e: RunEvent) => {
    switch (e.type) {
      case "step":
        setSteps((prev) =>
          prev.map((s) =>
            s.id === e.step
              ? { ...s, status: e.status, detail: e.detail ?? s.detail }
              : s,
          ),
        );
        break;
      case "ivy":
        setIvy({
          doc_url: e.doc_url,
          doc_sharing: e.doc_sharing,
          action_items: e.action_items,
        });
        break;
      case "milo":
        setMilo({ ticket_summary: e.ticket_summary, milo_overall: e.milo_overall });
        break;
      case "capture_waiting":
        // Live standup: the bot is in the meeting and the run is parked at the
        // capture interrupt. The start SSE ends after this; we switch to the
        // poller-driven "capturing" phase and poll /status from here.
        setPhase("capturing");
        setSteps((prev) =>
          prev.map((s) => (s.id === "capture" ? { ...s, status: "waiting" } : s)),
        );
        break;
      case "approval_required":
        // Dex ∥ Vera have composed; NOTHING has been sent. The stream ends here
        // and the operator decides item by item.
        setApproval({
          items: e.items,
          doc_url: e.doc_url,
          doc_sharing: e.doc_sharing,
          required_doc_sharing: e.required_doc_sharing,
        });
        setPhase("approval");
        break;
      case "approval_decided":
        setApproval(null);
        break;
      case "dex":
        setDex(e.result);
        break;
      case "vera":
        setVera(e.result);
        break;
      case "report":
        setReport({ report: e.report, workflow_status: e.workflow_status });
        break;
      case "done":
        setPhase("done");
        break;
      case "error": {
        const m = e.message;
        const msg = typeof m === "string" ? m : JSON.stringify(m);
        setError(msg);
        setPhase("error");
        break;
      }
    }
  }, []);

  // Read the text/event-stream body frame by frame (`data: {json}\n\n`).
  const consume = useCallback(
    async (res: Response) => {
      if (!res.ok || !res.body) {
        setError(
          res.status === 401
            ? "Your session expired — please sign in again."
            : `Run failed (${res.status}).`,
        );
        setPhase("error");
        return;
      }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split("\n\n");
        buffer = frames.pop() ?? "";
        for (const frame of frames) {
          const line = frame.split("\n").find((l) => l.startsWith("data:"));
          if (!line) continue;
          try {
            applyEvent(JSON.parse(line.slice(5).trim()) as RunEvent);
          } catch {
            // ignore a malformed frame rather than tear down the run
          }
        }
      }
    },
    [applyEvent],
  );

  // Start a run. With no argument this is the demo run (seed fixture); with a
  // Meet link it POSTs {phase:"start", meeting_url} so the backend dispatches the
  // Attendee bot to a real meeting instead of seeding the fixture. Called only as
  // `start()` / `start(url)` — never wired straight to onClick, which would pass
  // a MouseEvent as the URL.
  const start = useCallback(
    async (meetingUrl?: string) => {
      setSteps(freshSteps());
      setIvy(null);
      setMilo(null);
      setDex(null);
      setVera(null);
      setReport(null);
      setError(null);
      setEnding(false);
      setFastPoll(false);
      setApproval(null);
      setSubmitting(false);
      setPhase("running");
      try {
        const body: { phase: "start"; meeting_url?: string } = { phase: "start" };
        if (meetingUrl) body.meeting_url = meetingUrl;
        const res = await fetch("/api/operator/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        await consume(res);
      } catch {
        setError("Couldn't reach the run service.");
        setPhase("error");
      }
    },
    [consume],
  );

  // Send the operator's per-item decision. Only the ticked items are delivered;
  // an empty list finishes the run with nothing sent.
  const submitApproval = useCallback(
    async (approved: string[]) => {
      setSubmitting(true);
      setError(null);
      setPhase("running");
      try {
        const res = await fetch("/api/operator/run", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ phase: "resume", decision: { approved } }),
        });
        await consume(res);
      } catch {
        setError("Couldn't reach the run service. Your decision was not sent.");
        setPhase("approval");
      } finally {
        setSubmitting(false);
      }
    },
    [consume],
  );

  const joinStandup = useCallback(() => {
    const url = standupUrl.trim();
    if (!url) return;
    void start(url);
  }, [standupUrl, start]);

  // While a live standup is parked at the capture interrupt, the start SSE has
  // ended and the background poller drives the run — so poll /status and fold the
  // snapshot into the same panels the stream would have populated.
  const applyStatus = useCallback((s: StatusResponse) => {
    if (s.doc_url || (s.action_items && s.action_items.length)) {
      setIvy({
        doc_url: s.doc_url ?? "",
        doc_sharing: s.doc_sharing,
        action_items: s.action_items ?? [],
      });
    }
    if (s.ticket_summary) {
      setMilo({
        ticket_summary: s.ticket_summary,
        milo_overall: s.milo_overall ?? s.ticket_summary.status,
      });
    }
    if (s.dex_status) setDex(s.dex_status);
    if (s.vera_status) setVera(s.vera_status);
    if (s.report) {
      setReport({ report: s.report, workflow_status: s.workflow_status ?? "COMPLETE" });
    }

    if (s.phase === "awaiting_approval" && s.approval) {
      // The headless (poller-driven) run reached the approval pause.
      setSteps(stepsUpTo("approval", "waiting"));
      setApproval(s.approval);
      setPhase("approval");
      setEnding(false);
      setFastPoll(false);
    } else if (s.phase === "done") {
      setSteps(allDone());
      setPhase("done");
      setEnding(false);
      setFastPoll(false);
    } else if (s.phase === "capture_waiting") {
      setSteps(stepsUpTo("capture", "waiting"));
      setPhase("capturing");
      // Still parked at capture — keep ending/fastPoll unchanged.
    } else {
      // running: the poller is advancing the run between capture and the fan-out.
      // The bot has LEFT and the pipeline is drafting the recap / filing tickets —
      // this is NOT "in the meeting", so use its own phase (no live dot, no End-call).
      setSteps(stepsUpTo(CURRENT_TO_STEP[s.current_step ?? ""] ?? "capture", "active"));
      setPhase("processing");
      setEnding(false);
      setFastPoll(false);
    }
  }, []);

  // Poll /status while the poller owns the run (no live stream attached): during
  // "capturing" (bot in the meeting) AND "processing" (bot left, pipeline drafting).
  // The effect stops once applyStatus moves the phase off those. fastPoll (2 s,
  // set by endCall) surfaces the post-leave advancement quickly; otherwise 5 s.
  // Non-2xx is surfaced (not silently swallowed): a 401 means the session lapsed.
  useEffect(() => {
    if (phase !== "capturing" && phase !== "processing") return;
    let cancelled = false;
    const poll = async () => {
      try {
        const res = await fetch("/api/operator/status", { cache: "no-store" });
        if (cancelled) return;
        if (res.status === 401) {
          setError("Your session expired — please sign in again.");
          setPhase("error");
          return;
        }
        if (!res.ok) {
          // Keep polling (transient), but stop pretending everything is fine.
          setError(`Couldn't read run status (${res.status}). Retrying…`);
          return;
        }
        const s = (await res.json()) as StatusResponse;
        if (!cancelled && s && s.phase) applyStatus(s);
      } catch {
        // transient — keep polling
      }
    };
    void poll();
    const intervalMs = fastPoll ? 2000 : 5000;
    const id = setInterval(poll, intervalMs);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [phase, fastPoll, applyStatus]);

  // Manual "End call": ask the capture bot to leave now. The server's
  // _advance_after_leave background task and the regular capture poller race to
  // finalize the transcript and advance the run. We:
  //   1. Keep `ending` true so the button shows "Ending…" until applyStatus clears
  //      it when the pipeline actually moves forward.
  //   2. Switch to fast polling (2 s) so progress is reflected quickly.
  //   3. Fire one immediate status check 2 s after leave.
  // A non-2xx /leave response is surfaced (a failed leave no longer strands the UI
  // on "Ending…" forever) and `ending` is reset so the operator can retry.
  const endCall = useCallback(async () => {
    setEnding(true);
    setFastPoll(true);
    try {
      const res = await fetch("/api/operator/leave", { method: "POST" });
      if (res.status === 401) {
        setError("Your session expired — please sign in again.");
        setEnding(false);
        setPhase("error");
        return;
      }
      if (!res.ok) {
        const d = (await res.json().catch(() => ({}))) as { detail?: string };
        setError(d?.detail || `Couldn't end the call (${res.status}). Retry, or wait for the meeting to end.`);
        setEnding(false); // un-strand the button so the operator can retry
        return;
      }
      // Immediate check — the server's _advance_after_leave task polls every 2 s,
      // so 2 s gives it one tick to grab the finalized transcript.
      setTimeout(async () => {
        try {
          const r = await fetch("/api/operator/status", { cache: "no-store" });
          if (r.ok) {
            const s = (await r.json()) as StatusResponse;
            if (s && s.phase) applyStatus(s);
          }
        } catch {
          // transient — the fast-poll interval will catch it on the next tick
        }
      }, 2000);
    } catch {
      // Network error reaching the leave endpoint. Reset so the operator can retry;
      // the bot will still leave when the meeting ends naturally.
      setError("Couldn't reach the run service to end the call. Check your connection and retry.");
      setEnding(false);
    }
  }, [applyStatus]);

  const running = phase === "running";
  // capturing/processing are poller-driven phases where the operator shouldn't
  // start another run; treat both as busy. `ending` is NOT busy — it must stay
  // interactive so a stuck End call can be abandoned (escape hatch).
  const busy =
    running || phase === "capturing" || phase === "processing" || phase === "approval";
  const started = phase !== "idle";
  // Escape hatch: while "Ending…" the operator gets an Abandon control so a
  // non-advancing backend can never trap the UI on a dead screen.
  const showAbandon =
    phase === "capturing" || phase === "processing" || phase === "approval";
  const abandon = useCallback(() => {
    // Local reset only — no backend cancel exists (the poller keeps its own
    // record). This just frees the operator's screen so they can start again.
    setSteps(freshSteps());
    setIvy(null);
    setMilo(null);
    setDex(null);
    setVera(null);
    setReport(null);
    setError(null);
    setEnding(false);
    setFastPoll(false);
    setApproval(null);
    setSubmitting(false);
    setPhase("idle");
  }, []);
  return (
    <div className={styles.console}>
      <div className={styles.top}>
        <div>
          <h1 className={styles.title}>Pipeline run</h1>
          <p className={styles.lede}>
            An end-to-end run of the Layla graph — capture through report. Once
            Milo has filed the tickets, Dex and Vera draft the recap email and
            Slack notice, and you approve each one before anything is sent.
          </p>
        </div>
        <div className={styles.actions}>
          {phase === "done" && report && (
            <StatusBadge status={report.workflow_status} />
          )}
          {showAbandon && (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={abandon}
              title="Stop watching this run and return to idle. The backend run is not cancelled; nothing unapproved is ever sent."
            >
              Abandon
            </button>
          )}
          <button className="btn btn-primary" onClick={() => start()} disabled={busy}>
            {running ? (
              <>
                <span className={styles.spinner} /> Running…
              </>
            ) : started ? (
              "Run again"
            ) : (
              "Start demo run"
            )}
          </button>
        </div>
      </div>

      {/* Visual Pipeline DAG Flow */}
      <PipelineFlow steps={steps} />

      <form
        className={styles.standup}
        onSubmit={(e) => {
          e.preventDefault();
          joinStandup();
        }}
      >
        <div className={styles.standupText}>
          <span className={styles.standupTitle}>Join a live standup</span>
          <span className={styles.standupHint}>
            Paste a Google Meet link — Layla&apos;s bot joins the real meeting,
            captures it, then drafts the recap for your approval when it ends.
          </span>
        </div>
        <div className={styles.standupRow}>
          <input
            className={styles.standupInput}
            type="url"
            inputMode="url"
            placeholder="https://meet.google.com/abc-defg-hij"
            value={standupUrl}
            onChange={(e) => setStandupUrl(e.target.value)}
            disabled={busy}
            aria-label="Google Meet link"
          />
          <button
            type="submit"
            className="btn btn-secondary"
            disabled={busy || !standupUrl.trim()}
          >
            Join live standup
          </button>
        </div>
      </form>

      {phase === "idle" ? (
        <div className={styles.empty}>
          <h2 className={styles.emptyTitle}>Nothing running yet</h2>
          <p className={styles.emptyText}>
            Start a run to watch Layla capture the meeting, draft the recap, file
            tickets, then draft the email and Slack notice for your approval.
          </p>
          <button className="btn btn-primary btn-lg" onClick={() => start()}>
            Start demo run
          </button>
        </div>
      ) : (
        <div className={styles.layout}>
          <div className={styles.rail}>
            <PipelineStepper steps={steps} />
          </div>
          <div className={styles.content}>
            {error && (
              <div className={styles.error} role="alert">
                {typeof error === "string" ? error : JSON.stringify(error)}
              </div>
            )}
            {phase === "capturing" && (
              <div className={styles.capturing} role="status">
                <div className={styles.capturingText}>
                  <span className={styles.capturingTitle}>
                    <span className={styles.liveDot} /> Layla is in the meeting
                  </span>
                  <span className={styles.capturingHint}>
                    Capturing live — the recap starts automatically when the
                    meeting ends. End the call to wrap up now with what&apos;s
                    been captured.
                  </span>
                </div>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={endCall}
                  disabled={ending}
                >
                  {ending ? "Ending…" : "End call"}
                </button>
              </div>
            )}
            {phase === "processing" && (
              <div className={styles.capturing} role="status" aria-live="polite">
                <div className={styles.capturingText}>
                  <span className={styles.capturingTitle}>
                    <span className={styles.spinner} /> Processing the recap
                  </span>
                  <span className={styles.capturingHint}>
                    The bot has left — Layla is drafting the doc, filing tickets,
                    and drafting the recap and Slack notice for your approval.
                    This updates automatically.
                  </span>
                </div>
              </div>
            )}
            {phase === "approval" && approval && (
              <ApprovalPanel
                request={approval}
                submitting={submitting}
                onSubmit={submitApproval}
              />
            )}
            <ResultsPanels
              ivy={ivy}
              milo={milo}
              dex={dex}
              vera={vera}
              report={report}
            />
          </div>
        </div>
      )}
    </div>
  );
}
