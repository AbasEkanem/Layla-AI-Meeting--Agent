"use client";

import { useMemo, useState } from "react";
import type { ApprovalItem, ApprovalRequest } from "@/lib/types";
import StatusBadge from "./StatusBadge";
import styles from "./approval.module.css";

/**
 * The operator's approval step. Nothing has been sent when this renders: Dex has
 * only created Gmail drafts and Vera has only composed Slack messages. Each item is
 * shown exactly as it would go out (email previews are read back from Gmail by the
 * backend), and NOTHING is pre-selected — the operator ticks each item to send.
 * Items the backend blocked (not a confirmed recipient/channel, unreadable draft,
 * …) can never be selected.
 */
export default function ApprovalPanel({
  request,
  submitting,
  onSubmit,
}: {
  request: ApprovalRequest;
  submitting: boolean;
  onSubmit: (approved: string[]) => void;
}) {
  const approvable = useMemo(
    () => request.items.filter((i) => !i.blocked_reason).map((i) => i.id),
    [request.items],
  );
  const [selected, setSelected] = useState<Set<string>>(() => new Set());

  const toggle = (id: string) =>
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const emails = request.items.filter((i) => i.kind === "email");
  const slack = request.items.filter((i) => i.kind === "slack");
  const count = selected.size;
  const sharingTooNarrow =
    request.doc_sharing === "restricted" && request.required_doc_sharing !== "restricted";

  return (
    <section className={styles.approval} aria-label="Approve outgoing messages">
      <div className={styles.head}>
        <div>
          <h2 className={styles.title}>Review before anything is sent</h2>
          <p className={styles.lede}>
            Nothing has been sent yet. Tick each email and Slack message you want to
            go out; everything left unticked stays unsent.
          </p>
        </div>
        <div className={styles.bulk}>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setSelected(new Set(approvable))}
            disabled={submitting || approvable.length === 0}
          >
            Select all
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setSelected(new Set())}
            disabled={submitting || count === 0}
          >
            Clear
          </button>
        </div>
      </div>

      {sharingTooNarrow && (
        <div className={styles.warn} role="note">
          The meeting doc is <strong>restricted</strong>, but these destinations need{" "}
          <strong>{request.required_doc_sharing}</strong> access to open it.
          Recipients may not be able to open the link.
        </div>
      )}

      {emails.length > 0 && (
        <div className={styles.group}>
          <div className={styles.groupTitle}>
            Emails <span className={styles.agent}>Dex · Gmail drafts</span>
          </div>
          {emails.map((item) => (
            <ItemRow
              key={item.id}
              item={item}
              checked={selected.has(item.id)}
              disabled={submitting}
              onToggle={toggle}
            />
          ))}
        </div>
      )}

      {slack.length > 0 && (
        <div className={styles.group}>
          <div className={styles.groupTitle}>
            Slack <span className={styles.agent}>Vera · not yet posted</span>
          </div>
          {slack.map((item) => (
            <ItemRow
              key={item.id}
              item={item}
              checked={selected.has(item.id)}
              disabled={submitting}
              onToggle={toggle}
            />
          ))}
        </div>
      )}

      <div className={styles.footer}>
        <span className={styles.count}>
          {count === 0
            ? "Nothing selected — finishing will send nothing."
            : `${count} of ${approvable.length} selected to send.`}
        </span>
        <button
          type="button"
          className="btn btn-primary"
          disabled={submitting}
          onClick={() => onSubmit([...selected])}
        >
          {submitting
            ? "Submitting…"
            : count === 0
              ? "Send nothing & finish"
              : `Send ${count} approved`}
        </button>
      </div>
    </section>
  );
}

function ItemRow({
  item,
  checked,
  disabled,
  onToggle,
}: {
  item: ApprovalItem;
  checked: boolean;
  disabled: boolean;
  onToggle: (id: string) => void;
}) {
  const blocked = Boolean(item.blocked_reason);
  const inputId = `approve-${item.id}`;
  return (
    <div className={`${styles.item} ${blocked ? styles.itemBlocked : ""}`}>
      <div className={styles.itemHead}>
        <input
          id={inputId}
          type="checkbox"
          className={styles.check}
          checked={checked && !blocked}
          disabled={blocked || disabled}
          onChange={() => onToggle(item.id)}
        />
        <label htmlFor={inputId} className={styles.itemLabel}>
          {item.kind === "email" ? (
            <>
              <span className={styles.target}>{item.to?.join(", ") || item.target}</span>
              <span className={styles.subject}>{item.subject}</span>
            </>
          ) : (
            <>
              <span className={styles.target}>{item.target}</span>
              <span className={styles.subject}>
                {item.slack_kind === "dm" ? "Direct message" : "Channel post"}
                {item.thread_replies && item.thread_replies.length > 0
                  ? ` + ${item.thread_replies.length} thread reply`
                  : ""}
              </span>
            </>
          )}
        </label>
        <div className={styles.badges}>
          {item.external && <StatusBadge status="external" />}
          {blocked && <StatusBadge status="blocked" />}
        </div>
      </div>

      {blocked && <div className={styles.blocked}>Blocked: {item.blocked_reason}</div>}

      {item.kind === "email" && (item.cc?.length || item.bcc?.length) ? (
        <div className={styles.meta}>
          {item.cc?.length ? <span>Cc: {item.cc.join(", ")}</span> : null}
          {item.bcc?.length ? <span>Bcc: {item.bcc.join(", ")}</span> : null}
        </div>
      ) : null}

      <details className={styles.preview}>
        <summary>Preview</summary>
        <pre className={styles.body}>
          {item.kind === "email" ? item.body : item.text}
        </pre>
        {item.thread_replies?.map((r, i) => (
          <pre key={i} className={`${styles.body} ${styles.reply}`}>
            {r.text}
          </pre>
        ))}
      </details>
    </div>
  );
}
