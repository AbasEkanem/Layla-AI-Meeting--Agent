"use client";

import {
  useCallback,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import Image from "next/image";
import { useStickToBottom } from "use-stick-to-bottom";
import type { ChatEvent, ChatMessage } from "@/lib/types";
import { tools } from "@/components/ToolIcons";
import Marquee from "@/components/Marquee";
import Markdown from "./Markdown";
import styles from "./chat.module.css";

const TOOL_LABELS: Record<string, string> = {
  search_transcript: "Searching the meeting transcript…",
  web_search: "Searching the web…",
};

function toolLabel(name: string): string {
  return TOOL_LABELS[name] ?? "Working…";
}

export default function MeetingChat() {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toolStatus, setToolStatus] = useState<string | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  const { scrollRef, contentRef, isAtBottom, scrollToBottom } =
    useStickToBottom();

  const applyEvent = useCallback((e: ChatEvent) => {
    if (e.type === "tool") {
      setToolStatus(toolLabel(e.name));
    } else if (e.type === "token") {
      setToolStatus(null);
      setMessages((prev) => {
        const next = prev.slice();
        const last = next[next.length - 1];
        if (last && last.role === "assistant") {
          next[next.length - 1] = { ...last, content: last.content + e.text };
        }
        return next;
      });
    } else if (e.type === "error") {
      setToolStatus(null);
      const msg =
        typeof e.message === "string"
          ? e.message
          : // eslint-disable-next-line @typescript-eslint/no-explicit-any
            (e.message as any)?.message || (e.message as any)?.error || JSON.stringify(e.message);
      setError(msg);
    }
  }, []);

  const consume = useCallback(
    async (res: Response) => {
      if (!res.ok || !res.body) {
        setError(
          res.status === 401
            ? "Your session expired — please sign in again."
            : `Chat failed (${res.status}).`,
        );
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
            applyEvent(JSON.parse(line.slice(5).trim()) as ChatEvent);
          } catch {
            // ignore malformed frame
          }
        }
      }
    },
    [applyEvent],
  );

  const sendText = useCallback(
    async (questionText: string) => {
      const question = questionText.trim();
      if (!question || streaming) return;

      const history = messages;
      setMessages((prev) => [
        ...prev,
        { role: "user", content: question },
        { role: "assistant", content: "" },
      ]);
      setInput("");
      if (textareaRef.current) {
        textareaRef.current.style.height = "auto";
      }
      setError(null);
      setToolStatus(null);
      setStreaming(true);
      const controller = new AbortController();
      abortRef.current = controller;
      try {
        const res = await fetch("/api/operator/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: question, history }),
          signal: controller.signal,
        });
        await consume(res);
      } catch (err) {
        if ((err as Error)?.name !== "AbortError") {
          setError("Couldn't reach the chat service.");
        }
      } finally {
        setStreaming(false);
        setToolStatus(null);
        abortRef.current = null;
      }
    },
    [consume, messages, streaming],
  );

  const cancel = useCallback(() => {
    abortRef.current?.abort();
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (last && last.role === "assistant" && !last.content) {
        return prev.slice(0, -1);
      }
      return prev;
    });
  }, []);

  const onSubmit = useCallback(
    (e: FormEvent) => {
      e.preventDefault();
      void sendText(input);
    },
    [input, sendText],
  );

  const onKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        void sendText(input);
      }
    },
    [input, sendText],
  );

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    setInput(e.target.value);
    e.target.style.height = "auto";
    e.target.style.height = `${Math.min(e.target.scrollHeight, 180)}px`;
  };

  const empty = messages.length === 0;
  const hasText = input.trim().length > 0;

  // Shared Composer Card JSX
  const renderComposerCard = () => (
    <form className={styles.composerCard} onSubmit={onSubmit}>
      {/* Textarea */}
      <textarea
        ref={textareaRef}
        className={styles.input}
        placeholder="Write your message..."
        value={input}
        onChange={handleInputChange}
        onKeyDown={onKeyDown}
        rows={1}
        disabled={streaming}
        aria-label="Write your message"
      />

      {/* Bottom Controls Row: (+) [Default v] ---- (↑) */}
      <div className={styles.composerRow}>
        <div className={styles.composerLeft}>
          {/* Plus button */}
          <button
            type="button"
            className={styles.addBtn}
            title="Attach file or context"
            aria-label="Add attachment"
          >
            <svg
              width="16"
              height="16"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <line x1="12" x2="12" y1="5" y2="19" />
              <line x1="5" x2="19" y1="12" y2="12" />
            </svg>
          </button>

          {/* Model selector: Blue/cyan leaf icon + Default + chevron */}
          <button
            type="button"
            className={styles.modelSelector}
            title="Model: Default"
            aria-label="Select Model"
          >
            <span className={styles.modelSparkle}>
              <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor">
                <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z" />
              </svg>
            </span>
            <span>Default</span>
            <svg
              className={styles.modelChevron}
              width="10"
              height="10"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
              strokeLinecap="round"
            >
              <polyline points="6 9 12 15 18 9" />
            </svg>
          </button>
        </div>

        {/* Circular Send / Stop Button */}
        {streaming ? (
          <button
            type="button"
            className={`${styles.sendBtn} ${styles.stopBtn}`}
            onClick={cancel}
            title="Stop generating"
            aria-label="Stop generating"
          >
            <span className={styles.stopIcon} />
          </button>
        ) : (
          <button
            type="submit"
            className={`${styles.sendBtn} ${hasText ? styles.sendBtnActive : ""}`}
            disabled={!hasText}
            title="Send message"
            aria-label="Send message"
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <line x1="12" x2="12" y1="19" y2="5" />
              <polyline points="5 12 12 5 19 12" />
            </svg>
          </button>
        )}
      </div>
    </form>
  );

  return (
    <div className={styles.chat}>
      {/* ── If Empty: Perfect Center Layout Matching Reference ───────────── */}
      {empty ? (
        <div className={styles.emptyState}>
          {/* 1. Hero Title */}
          <h1 className={styles.heroTitle}>Ask Layla anything about the meeting</h1>

          {/* 2. Scrolling marquee of the integrations Layla can reach */}
          <div className={styles.toolStrip}>
            <Marquee>
              {tools.map((t) => (
                <span key={t.name} className={styles.toolItem} title={t.name}>
                  <span className={styles.iconBox}>{t.icon}</span>
                  <span className={styles.toolLabel}>{t.name}</span>
                </span>
              ))}
            </Marquee>
          </div>

          {/* 3. Composer Card */}
          {renderComposerCard()}
        </div>
      ) : (
        /* ── If Messages Exist: Scrollable Thread + Pinned Composer ─────── */
        <>
          <div className={styles.threadWrap}>
            <div className={styles.thread} ref={scrollRef}>
              <div className={styles.threadInner} ref={contentRef} aria-live="polite">
                {messages.map((m, i) => {
                  const isUser = m.role === "user";
                  const isLastAssistant = !isUser && i === messages.length - 1;
                  const pending = isLastAssistant && streaming && !m.content;
                  return (
                    <div
                      key={i}
                      className={`${styles.row} ${isUser ? styles.rowUser : styles.rowAssistant}`}
                    >
                      {!isUser && (
                        <Image
                          className={styles.laylaAvatar}
                          src="/neural-logo.png"
                          alt="Layla"
                          width={28}
                          height={28}
                        />
                      )}
                      <div className={styles.message}>
                        {isUser ? (
                          <div className={styles.bubble}>{m.content}</div>
                        ) : pending ? (
                          <div className={styles.pending}>
                            {toolStatus ? (
                              <span className={styles.toolStatus}>
                                <svg
                                  width="12"
                                  height="12"
                                  viewBox="0 0 24 24"
                                  fill="none"
                                  stroke="currentColor"
                                  strokeWidth="2.5"
                                  strokeLinecap="round"
                                  strokeLinejoin="round"
                                >
                                  <circle cx="11" cy="11" r="8" />
                                  <line x1="21" x2="21" y1="16.65" y2="16.65" />
                                </svg>
                                {toolStatus}
                              </span>
                            ) : (
                              <span className={styles.typing}>
                                <span />
                                <span />
                                <span />
                              </span>
                            )}
                          </div>
                        ) : (
                          <Markdown>{m.content}</Markdown>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Scroll-to-bottom Floating Button */}
            {!isAtBottom && (
              <button
                type="button"
                className={styles.scrollBtn}
                onClick={() => scrollToBottom()}
                aria-label="Scroll to latest message"
                title="Scroll to latest"
              >
                <svg
                  width="16"
                  height="16"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="2.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M12 5v14M19 12l-7 7-7-7" />
                </svg>
              </button>
            )}
          </div>

          {/* Bottom Pinned Composer */}
          <div className={styles.pinnedComposerWrap}>
            {renderComposerCard()}
          </div>
        </>
      )}

      {error && (
        <div className={styles.error} role="alert">
          {error}
        </div>
      )}
    </div>
  );
}
