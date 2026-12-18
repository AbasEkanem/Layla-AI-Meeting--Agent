"use client";

import { useEffect, useState } from "react";
import type { TranscriptResponse } from "@/lib/types";
import styles from "./transcript.module.css";

type Props = {
  /** The run to show, or null when the panel is closed. */
  threadId: string | null;
  title?: string;
  onClose: () => void;
};

/**
 * Right-hand drawer showing one run's diarized transcript.
 *
 * Reads GET /api/operator/transcript?thread_id=… (authenticated Next proxy →
 * server.py /transcript). While a live capture is in progress the backend has no
 * transcript yet, so the panel shows a waiting state and — when `live` — the parent
 * re-polls. Speaker turns render from `segments`; the plain `text` is the fallback
 * when diarization produced no segments.
 */
export default function TranscriptPanel({ threadId, title, onClose }: Props) {
  const [data, setData] = useState<TranscriptResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!threadId) {
      setData(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    setError(null);
    (async () => {
      try {
        const res = await fetch(
          `/api/operator/transcript?thread_id=${encodeURIComponent(threadId)}`,
          { cache: "no-store" },
        );
        if (cancelled) return;
        if (!res.ok) {
          setError(
            res.status === 401
              ? "Your session expired — please sign in again."
              : `Couldn't load the transcript (${res.status}).`,
          );
          return;
        }
        setData((await res.json()) as TranscriptResponse);
      } catch {
        if (!cancelled) setError("Couldn't reach the run service.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [threadId]);

  if (!threadId) return null;

  const segments = data?.segments ?? [];
  const hasSegments = segments.length > 0;
  const hasText = Boolean((data?.text ?? "").trim());

  return (
    <aside className={styles.panel} aria-label="Meeting transcript">
      <div className={styles.head}>
        <div className={styles.headText}>
          <span className={styles.headTitle}>{title || data?.title || "Meeting transcript"}</span>
          {data?.source && <span className={styles.headMeta}>{data.source}</span>}
        </div>
        <button
          type="button"
          className={styles.close}
          onClick={onClose}
          aria-label="Close transcript"
          title="Close"
        >
          ✕
        </button>
      </div>

      <div className={styles.body}>
        {loading && !data && <p className={styles.muted}>Loading transcript…</p>}
        {error && (
          <p className={styles.error} role="alert">
            {error}
          </p>
        )}
        {!loading && !error && !hasSegments && !hasText && (
          <p className={styles.muted}>
            No transcript yet — Layla is still capturing this meeting. This panel
            updates automatically once the transcript is ready.
          </p>
        )}

        {hasSegments &&
          segments.map((s, i) => (
            <div key={s.segment_id ?? i} className={styles.turn}>
              <span className={styles.speaker}>{s.speaker_label ?? "Speaker"}</span>
              <span className={styles.utterance}>{s.text}</span>
            </div>
          ))}

        {!hasSegments && hasText && (
          <p className={styles.plainText}>{data?.text}</p>
        )}

        {data?.confidence != null && hasSegments && (
          <p className={styles.foot}>
            Confidence {Math.round((data.confidence ?? 0) * 100)}%
          </p>
        )}
      </div>
    </aside>
  );
}
