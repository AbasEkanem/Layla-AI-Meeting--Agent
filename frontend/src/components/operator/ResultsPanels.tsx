import type {
  ActionItem,
  DexResult,
  DocSharing,
  MiloOverall,
  TicketSummary,
  VeraResult,
  WorkflowStatus,
} from "@/lib/types";
import StatusBadge from "./StatusBadge";
import Markdown from "./Markdown";
import styles from "./operator.module.css";

type IvyData = {
  doc_url: string;
  doc_sharing: DocSharing;
  action_items: ActionItem[];
};
type MiloData = { ticket_summary: TicketSummary; milo_overall: MiloOverall };
type ReportData = { report: string; workflow_status: WorkflowStatus };

type Props = {
  ivy: IvyData | null;
  milo: MiloData | null;
  dex: DexResult | null;
  vera: VeraResult | null;
  report: ReportData | null;
};

function MiloPanel({ milo }: { milo: MiloData }) {
  const t = milo.ticket_summary;
  return (
    <section className={styles.panel} aria-label="Tickets">
      <div className={styles.panelHead}>
        <span className={styles.panelTitle}>
          Tickets <span className={styles.agentTag}>Milo</span>
        </span>
        <StatusBadge status={milo.milo_overall} />
      </div>
      <div className={styles.subhead}>
        <a className={styles.link} href={t.board_url} target="_blank" rel="noreferrer">
          {t.project_key} board
        </a>
        <span className={styles.muted}>
          {t.tickets.length} filed · {t.unassigned_count} unassigned
        </span>
      </div>
      <div className={styles.tickets}>
        {t.tickets.map((tk) => (
          <div key={tk.key} className={styles.ticket}>
            <div className={styles.ticketTop}>
              <a
                className={styles.ticketKey}
                href={tk.url}
                target="_blank"
                rel="noreferrer"
              >
                {tk.key}
              </a>
              {tk.priority && <StatusBadge status={tk.priority} />}
            </div>
            <div className={styles.ticketSummary}>{tk.summary}</div>
            <div className={styles.ticketMeta}>
              {tk.assignee_email ?? "unassigned"}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

function FanoutPanel({
  title,
  agent,
  overall,
  targets,
}: {
  title: string;
  agent: string;
  overall: string;
  targets: { target: string; status: "sent" | "failed"; url?: string | null; error?: string | null }[];
}) {
  return (
    <section className={styles.panel} aria-label={title}>
      <div className={styles.panelHead}>
        <span className={styles.panelTitle}>
          {title} <span className={styles.agentTag}>{agent}</span>
        </span>
        <StatusBadge status={overall} />
      </div>
      <div className={styles.targets}>
        {targets.map((p) => (
          <div key={p.target} className={styles.target}>
            <div>
              <div className={styles.targetName}>
                {p.url ? (
                  <a className={styles.link} href={p.url} target="_blank" rel="noreferrer">
                    {p.target}
                  </a>
                ) : (
                  p.target
                )}
              </div>
              {p.error && (
                <div className={styles.targetErr}>
                  {typeof p.error === "string" ? p.error : JSON.stringify(p.error)}
                </div>
              )}
            </div>
            <StatusBadge status={p.status} />
          </div>
        ))}
      </div>
    </section>
  );
}

function IvyPanel({ ivy }: { ivy: IvyData }) {
  return (
    <section className={styles.panel} aria-label="Recap & action items">
      <div className={styles.panelHead}>
        <span className={styles.panelTitle}>
          Recap & action items <span className={styles.agentTag}>Ivy</span>
        </span>
        <StatusBadge status={ivy.doc_sharing} />
      </div>
      <a className={styles.link} href={ivy.doc_url} target="_blank" rel="noreferrer">
        {ivy.doc_url}
      </a>
      <div className={styles.subhead} style={{ marginTop: "var(--space-4)" }}>
        <strong>{ivy.action_items.length} action items</strong>
      </div>
      <div className={styles.items}>
        {ivy.action_items.map((a) => (
          <div key={a.item_id} className={styles.item}>
            <div className={styles.itemTask}>{a.task}</div>
            <div className={styles.metaRow}>
              {a.owner_claim ? (
                <span className={`${styles.meta} ${styles.ownerClaim}`}>
                  heard: {a.owner_claim}
                </span>
              ) : (
                <span className={styles.meta}>unassigned</span>
              )}
              {a.priority_signal && (
                <span className={styles.meta}>{a.priority_signal}</span>
              )}
              {a.deadline_claim && (
                <span className={styles.meta}>due: {a.deadline_claim}</span>
              )}
              <span className={styles.meta}>
                {a.source_segment_ids.length} segments
              </span>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}

function ReportPanel({ report }: { report: ReportData }) {
  return (
    <section className={styles.panel} aria-label="Report">
      <div className={styles.panelHead}>
        <span className={styles.panelTitle}>
          Report & memory <span className={styles.agentTag}>Layla · close</span>
        </span>
        <StatusBadge status={report.workflow_status} />
      </div>
      <div className={styles.report}>
        <Markdown>{report.report}</Markdown>
      </div>
    </section>
  );
}

/** Renders whichever result panels have data, in graph order. */
export default function ResultsPanels({ ivy, milo, dex, vera, report }: Props) {
  return (
    <>
      {ivy && <IvyPanel ivy={ivy} />}
      {milo && <MiloPanel milo={milo} />}
      {dex && (
        <FanoutPanel title="Email" agent="Dex" overall={dex.overall} targets={dex.per_target} />
      )}
      {vera && (
        <FanoutPanel title="Slack" agent="Vera" overall={vera.overall} targets={vera.per_target} />
      )}
      {report && <ReportPanel report={report} />}
    </>
  );
}
