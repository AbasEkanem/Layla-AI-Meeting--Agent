"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Image from "next/image";
import { logout } from "@/app/actions/auth";
import UserAvatar from "./operator/UserAvatar";
import TranscriptPanel from "./operator/TranscriptPanel";
import type { RunSummary } from "@/lib/types";

export type ShellUser = { name?: string; email: string; picture?: string };

type Tab = "chat" | "pipeline";

interface ShellProps {
  children: React.ReactNode;
  tab?: Tab;
  onTabChange?: (t: Tab) => void;
  onNewChat?: () => void;
  user?: ShellUser;
}

export default function Shell({
  children,
  tab,
  onTabChange,
  onNewChat,
  user,
}: ShellProps) {
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [transcriptMenuOpen, setTranscriptMenuOpen] = useState(false);
  const settingsRef = useRef<HTMLDivElement>(null);
  const transcriptRef = useRef<HTMLDivElement>(null);

  /* Close settings or transcript dropdown when clicking outside */
  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (settingsRef.current && !settingsRef.current.contains(e.target as Node)) {
        setSettingsOpen(false);
      }
      if (transcriptRef.current && !transcriptRef.current.contains(e.target as Node)) {
        setTranscriptMenuOpen(false);
      }
    };
    document.addEventListener("click", handler);
    return () => document.removeEventListener("click", handler);
  }, []);

  const setTheme = (mode: "light" | "dark") => {
    document.documentElement.classList.toggle("dark", mode === "dark");
    try { localStorage.setItem("theme", mode); } catch {}
    setSettingsOpen(false);
  };
  const activeTab = tab ?? "chat";

  const [recents, setRecents] = useState([
    "Acme weekly sync",
    "OAuth fix review",
    "Q4 roadmap planning",
    "Onboarding retro",
  ]);

  // Real past runs from the checkpointer (server.py GET /runs via the Next proxy),
  // newest first. Replaces the former hardcoded transcript fixture.
  const [transcripts, setTranscripts] = useState<RunSummary[]>([]);
  const [transcriptsLoading, setTranscriptsLoading] = useState(false);
  const [transcriptsError, setTranscriptsError] = useState<string | null>(null);
  // The run whose transcript is open in the right-hand drawer (null = closed).
  const [openTranscript, setOpenTranscript] = useState<RunSummary | null>(null);

  const loadTranscripts = useCallback(async () => {
    setTranscriptsLoading(true);
    setTranscriptsError(null);
    try {
      const res = await fetch("/api/operator/runs", { cache: "no-store" });
      if (!res.ok) {
        setTranscriptsError(
          res.status === 401
            ? "Your session expired — please sign in again."
            : `Couldn't load transcripts (${res.status}).`,
        );
        return;
      }
      const data = (await res.json()) as { runs?: RunSummary[] };
      setTranscripts(data.runs ?? []);
    } catch {
      setTranscriptsError("Couldn't reach the run service.");
    } finally {
      setTranscriptsLoading(false);
    }
  }, []);

  // Load once on mount, and refresh whenever the menu is opened (so a run that
  // just finished appears without a reload).
  useEffect(() => {
    void loadTranscripts();
  }, [loadTranscripts]);

  const openTranscriptMenu = useCallback(() => {
    setTranscriptMenuOpen((o): boolean => {
      const next = !o;
      if (next) void loadTranscripts();
      return next;
    });
  }, [loadTranscripts]);

  const deleteRecent = (name: string) =>
    setRecents((r) => r.filter((x) => x !== name));

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-white text-gray-900 dark:bg-[#07080e] dark:text-[#f1f5f9] font-sans antialiased">
      {/* ── Left Iconic Navigation Rail (Matches Screenshot) ──────────────── */}
      <aside
        className="relative z-40 flex w-14 shrink-0 flex-col items-center justify-between gap-4 overflow-y-auto border-r border-gray-200 bg-gray-50 dark:border-[#151926] dark:bg-[#07080d] py-3.5"
        aria-label="Sidebar Rail"
      >
        {/* Top: Window / Sidebar Split Toggle Icon */}
        <div className="flex flex-col items-center gap-4">
          <button
            type="button"
            onClick={() => setDrawerOpen(!drawerOpen)}
            title="Toggle sidebar drawer"
            aria-label="Toggle sidebar drawer"
            className="grid h-9 w-9 place-items-center rounded-lg text-gray-500 transition-colors hover:bg-gray-200 hover:text-gray-900 dark:text-[#94a3b8] dark:hover:bg-[#121624] dark:hover:text-[#f8fafc]"
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            >
              <rect width="18" height="18" x="3" y="3" rx="2" />
              <path d="M9 3v18" />
            </svg>
          </button>

          {/* New chat */}
          <button
            type="button"
            onClick={() => {
              onNewChat?.();
              onTabChange?.("chat");
            }}
            title="New chat"
            aria-label="New chat"
            className="grid h-9 w-9 place-items-center rounded-xl border border-gray-300 bg-white text-gray-700 shadow-sm transition-colors hover:border-[#2563eb]/60 hover:bg-gray-100 hover:text-gray-900 dark:border-[#1f2740] dark:bg-[#0f1424] dark:text-[#cbd5e1] dark:hover:bg-[#151c33] dark:hover:text-white dark:shadow-none"
          >
            <svg
              width="17"
              height="17"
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

          {/* Nav Icons Stack */}
          <div className="flex flex-col items-center gap-2 pt-1">
            {/* 1. Chat Icon (Active Blue Button in reference) */}
            {/* 1. Chat Icon — modern rounded-square speech bubble */}
            <button
              type="button"
              onClick={() => onTabChange?.("chat")}
              title="Chat UI"
              aria-label="Chat UI"
              className={`relative grid h-9 w-9 place-items-center rounded-xl transition-all duration-150 ${
                activeTab === "chat"
                  ? "bg-[#2563eb] text-white shadow-[0_0_16px_rgba(37,99,235,0.45)]"
                  : "text-gray-500 hover:bg-gray-200 hover:text-gray-900 dark:text-[#94a3b8] dark:hover:bg-[#121624] dark:hover:text-[#f8fafc]"
              }`}
            >
              <svg
                width="18"
                height="18"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.9"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                {/* Rounded square body */}
                <path d="M20 2H4a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h3l3 3 3-3h7a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2z" />
                {/* Three dot indicators */}
                <circle cx="9" cy="11" r="0.9" fill="currentColor" stroke="none" />
                <circle cx="12" cy="11" r="0.9" fill="currentColor" stroke="none" />
                <circle cx="15" cy="11" r="0.9" fill="currentColor" stroke="none" />
              </svg>
            </button>



            {/* 4. 3D Cube Icon (Routes to Operator Pipeline) */}
            <button
              type="button"
              onClick={() => onTabChange?.("pipeline")}
              title="Operator Pipeline Graph"
              aria-label="Operator Pipeline Graph"
              className={`relative grid h-9 w-9 place-items-center rounded-xl transition-all duration-150 ${
                activeTab === "pipeline"
                  ? "bg-[#2563eb] text-white shadow-[0_0_16px_rgba(37,99,235,0.45)]"
                  : "text-gray-500 hover:bg-gray-200 hover:text-gray-900 dark:text-[#717b94] dark:hover:bg-[#121624] dark:hover:text-[#f8fafc]"
              }`}
            >
              <svg
                width="17"
                height="17"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <path d="m21.12 6.4-6.05-3.5a2 2 0 0 0-2.14 0L6.88 6.4a2 2 0 0 0-1 1.73v7a2 2 0 0 0 1 1.73l6.05 3.5a2 2 0 0 0 2.14 0l6.05-3.5a2 2 0 0 0 1-1.73v-7a2 2 0 0 0-1-1.73z" />
                <path d="m3.27 6.96 8.73 5.05 8.73-5.05" />
                <path d="M12 22.08V12" />
              </svg>
            </button>

            {/* 5. Transcripts Icon — opens fixed popup menu */}
            <div ref={transcriptRef} className="relative">
              <button
                type="button"
                title="Meeting Transcripts"
                aria-label="Meeting Transcripts"
                onClick={openTranscriptMenu}
                className={`grid h-9 w-9 place-items-center rounded-lg transition-colors ${
                  transcriptMenuOpen
                    ? "bg-gray-200 text-gray-900 dark:bg-[#121624] dark:text-[#f8fafc]"
                    : "text-gray-500 hover:bg-gray-200 hover:text-gray-900 dark:text-[#717b94] dark:hover:bg-[#121624] dark:hover:text-[#f8fafc]"
                }`}
              >
                <svg
                  width="17"
                  height="17"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M14.5 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7.5L14.5 2z" />
                  <polyline points="14 2 14 8 20 8" />
                  <line x1="16" x2="8" y1="13" y2="13" />
                  <line x1="16" x2="8" y1="17" y2="17" />
                  <line x1="10" x2="8" y1="9" y2="9" />
                </svg>
              </button>

              {/* Transcript popup — pops out to the right */}
              {transcriptMenuOpen && (
                <div
                  className="fixed left-[58px] z-50 w-56 rounded-xl border border-gray-200 bg-white py-1 shadow-2xl dark:border-[#1f2740] dark:bg-[#090c18]"
                  style={{ bottom: "auto", top: "auto", transform: "translateY(-50%)" }}
                  role="menu"
                  aria-label="Transcript list"
                >
                  <p className="px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-[#475569]">
                    Transcripts
                  </p>
                  {transcriptsLoading && transcripts.length === 0 ? (
                    <p className="px-3 py-2 text-xs text-[#5a6782]">Loading…</p>
                  ) : transcriptsError ? (
                    <p className="px-3 py-2 text-xs text-red-400">{transcriptsError}</p>
                  ) : transcripts.length === 0 ? (
                    <p className="px-3 py-2 text-xs text-[#5a6782]">No transcripts yet</p>
                  ) : (
                    transcripts.map((t) => (
                      <button
                        key={t.thread_id}
                        type="button"
                        onClick={() => {
                          setOpenTranscript(t);
                          setTranscriptMenuOpen(false);
                        }}
                        className="flex w-full items-center gap-2 px-3 py-1.5 text-left hover:bg-gray-100 dark:hover:bg-[#131c30] transition-colors"
                        title={`${t.title} · ${t.transcript_chars} chars`}
                      >
                        <span className="flex-1 truncate text-xs text-gray-800 dark:text-[#cbd5e1]">
                          {t.title}
                        </span>
                        {t.has_transcript ? (
                          <span className="shrink-0 rounded px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wide text-gray-600 bg-gray-100 dark:text-[#7f8db3] dark:bg-[#151d30]">
                            {t.phase === "capture_waiting" ? "live" : t.phase}
                          </span>
                        ) : (
                          <span className="shrink-0 text-[9px] uppercase tracking-wide text-gray-400 dark:text-[#475569]">
                            empty
                          </span>
                        )}
                      </button>
                    ))
                  )}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Bottom: Settings, User Avatar */}
        <div className="flex flex-col items-center gap-3">
          {/* Settings Icon with theme dropdown */}
          <div ref={settingsRef} className="relative">
            <button
              type="button"
              onClick={() => setSettingsOpen((o) => !o)}
              title="Settings"
              aria-label="Settings"
              aria-expanded={settingsOpen}
              className={`grid h-8 w-8 place-items-center rounded-lg transition-colors ${
                settingsOpen
                  ? "bg-gray-200 text-gray-900 dark:bg-[#121624] dark:text-[#f8fafc]"
                  : "text-gray-500 hover:bg-gray-200 hover:text-gray-900 dark:text-[#717b94] dark:hover:bg-[#121624] dark:hover:text-[#f8fafc]"
              }`}
            >
              <svg
                width="17"
                height="17"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
              >
                <circle cx="12" cy="12" r="3" />
                <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1 0 2.83 2 2 0 0 1-2.83 0l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-2 2 2 2 0 0 1-2-2v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83 0 2 2 0 0 1 0-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1-2-2 2 2 0 0 1 2-2h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 0-2.83 2 2 0 0 1 2.83 0l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 2-2 2 2 0 0 1 2 2v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 0 2 2 0 0 1 0 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-.09a1.65 1.65 0 0 0-1.51 1z" />
              </svg>
            </button>

            {/* Theme dropdown — pops out to the right of the rail */}
            {settingsOpen && (
              <div
                className="fixed bottom-12 left-[58px] z-50 w-40 rounded-xl border border-gray-200 bg-white py-1 shadow-2xl dark:border-[#1f2740] dark:bg-[#090c18]"
                role="menu"
                aria-label="Theme options"
              >
                <p className="px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider text-gray-500 dark:text-[#475569]">
                  Theme
                </p>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => setTheme("light")}
                  className="flex w-full items-center gap-2.5 px-3 py-2 text-xs text-gray-700 hover:bg-gray-100 hover:text-gray-900 dark:text-[#cbd5e1] dark:hover:bg-[#131c30] dark:hover:text-white transition-colors"
                >
                  {/* Sun icon */}
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <circle cx="12" cy="12" r="4" />
                    <path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.41-1.41M17.66 6.34l1.41-1.41" />
                  </svg>
                  Light
                </button>
                <button
                  type="button"
                  role="menuitem"
                  onClick={() => setTheme("dark")}
                  className="flex w-full items-center gap-2.5 px-3 py-2 text-xs text-gray-700 hover:bg-gray-100 hover:text-gray-900 dark:text-[#cbd5e1] dark:hover:bg-[#131c30] dark:hover:text-white transition-colors"
                >
                  {/* Moon icon */}
                  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                    <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
                  </svg>
                  Dark
                </button>
              </div>
            )}
          </div>

          {/* Signed-in Google account */}
          {user && (
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              title={`${user.name || user.email}\n${user.email}`}
              aria-label={`Signed in as ${user.email}`}
              className="grid h-9 w-9 place-items-center rounded-full ring-1 ring-[#2563eb]/40 transition hover:ring-[#2563eb]"
            >
              <UserAvatar
                src={user.picture}
                name={user.name}
                email={user.email}
                size={32}
              />
            </button>
          )}
        </div>
      </aside>

      {/* ── Collapsible Flyout Drawer for Recents / Management ───────────── */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-20 bg-black/50"
          onClick={() => setDrawerOpen(false)}
        />
      )}
      <div
        aria-hidden={!drawerOpen}
        className={`fixed inset-y-0 left-14 z-30 flex w-64 flex-col border-r border-gray-200 bg-gray-50 dark:border-[#151926] dark:bg-[#090b14] p-4 shadow-2xl transition-transform duration-200 ease-out ${
          drawerOpen
            ? "translate-x-0"
            : "pointer-events-none -translate-x-[calc(100%+3.5rem)]"
        }`}
      >
        <div className="flex items-center justify-between pb-3 border-b border-gray-200 dark:border-[#182030]">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-blue-600/20 text-blue-400">
              <Image src="/neural-logo.png" alt="Layla" width={18} height={18} />
            </div>
            <span className="font-semibold text-sm text-gray-900 dark:text-white">Layla Operator</span>
          </div>
          <button
            onClick={() => setDrawerOpen(false)}
            className="text-gray-400 hover:text-gray-700 dark:text-slate-400 dark:hover:text-white"
          >
            ✕
          </button>
        </div>

        {/* New Chat Button */}
        <button
          onClick={() => {
            onNewChat?.();
            onTabChange?.("chat");
            setDrawerOpen(false);
          }}
          className="mt-4 flex w-full items-center gap-2 rounded-xl border border-gray-300 bg-white px-3 py-2 text-xs font-medium text-gray-800 shadow-sm hover:border-blue-500/50 hover:bg-gray-50 dark:border-[#222a3d] dark:bg-[#101524] dark:text-slate-200 dark:hover:bg-[#161d30] dark:shadow-none transition-colors"
        >
          <span className="text-blue-500 dark:text-blue-400 font-bold">+</span>
          <span>New Chat</span>
        </button>

        {/* Mode Switch */}
        <div className="mt-4 flex flex-col gap-1">
          <span className="text-[10px] font-bold uppercase tracking-wider text-gray-400 dark:text-slate-500 px-2 pb-1">
            Views
          </span>
          <button
            onClick={() => {
              onTabChange?.("chat");
              setDrawerOpen(false);
            }}
            className={`flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
              activeTab === "chat"
                ? "bg-blue-600/15 text-blue-600 dark:text-blue-400 border border-blue-600/30"
                : "text-gray-600 hover:bg-gray-200 hover:text-gray-900 dark:text-slate-400 dark:hover:bg-[#131826] dark:hover:text-slate-200"
            }`}
          >
            <span>💬</span>
            <span>Chat UI</span>
          </button>
          <button
            onClick={() => {
              onTabChange?.("pipeline");
              setDrawerOpen(false);
            }}
            className={`flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
              activeTab === "pipeline"
                ? "bg-blue-600/15 text-blue-600 dark:text-blue-400 border border-blue-600/30"
                : "text-gray-600 hover:bg-gray-200 hover:text-gray-900 dark:text-slate-400 dark:hover:bg-[#131826] dark:hover:text-slate-200"
            }`}
          >
            <span>🧊</span>
            <span>Operator Pipeline</span>
          </button>
        </div>

        {/* Recent Meetings */}
        <div className="mt-4 flex flex-1 flex-col min-h-0">
          <span className="text-[10px] font-bold uppercase tracking-wider text-gray-400 dark:text-slate-500 px-2 pb-1">
            Recent Meetings
          </span>
          <div className="flex-1 space-y-0.5 overflow-y-auto pr-1">
            {recents.map((r) => (
              <div key={r} className="group flex items-center gap-1 rounded-lg px-2 py-1 hover:bg-gray-200 dark:hover:bg-[#131826] transition-colors">
                <button
                  onClick={() => {
                    onTabChange?.("chat");
                    setDrawerOpen(false);
                  }}
                  className="flex-1 truncate text-left text-xs text-gray-700 group-hover:text-gray-900 dark:text-slate-400 dark:group-hover:text-slate-200 transition-colors"
                >
                  {r}
                </button>
                <button
                  onClick={() => deleteRecent(r)}
                  title="Delete"
                  aria-label={`Delete ${r}`}
                  className="shrink-0 opacity-0 group-hover:opacity-100 text-gray-400 hover:text-red-500 dark:text-slate-600 dark:hover:text-red-400 transition-all"
                >
                  <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                    <polyline points="3 6 5 6 21 6" />
                    <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
                    <path d="M10 11v6M14 11v6" />
                    <path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" />
                  </svg>
                </button>
              </div>
            ))}
          </div>
        </div>


        {/* Footer */}
        <div className="mt-auto border-t border-gray-200 dark:border-[#182030] pt-3 flex items-center justify-between">
          {user ? (
            <div className="flex min-w-0 items-center gap-2.5">
              <div className="min-w-0">
                <p className="truncate text-xs font-medium text-gray-800 dark:text-slate-200">
                  {user.name || user.email}
                </p>
                {user.name && (
                  <p className="truncate text-[11px] text-gray-500 dark:text-slate-500">
                    {user.email}
                  </p>
                )}
              </div>
            </div>
          ) : (
            <span className="text-xs text-gray-500 dark:text-slate-400">Session active</span>
          )}
          <form action={logout}>
            <button
              type="submit"
              className="text-xs text-gray-500 hover:text-gray-800 dark:text-slate-500 dark:hover:text-slate-200"
            >
              Sign out
            </button>
          </form>
        </div>
      </div>

      {/* ── Main Canvas Area ────────────────────────────────────────────── */}
      <div className="relative flex flex-1 flex-col overflow-hidden bg-white dark:bg-[#07080e]">

        {/* View Content */}
        <main className="flex min-h-0 w-full flex-1 flex-col overflow-hidden pt-2">
          {children}
        </main>
      </div>

      {/* ── Transcript Drawer (right) ────────────────────────────────────── */}
      <TranscriptPanel
        threadId={openTranscript?.thread_id ?? null}
        title={openTranscript?.title}
        onClose={() => setOpenTranscript(null)}
      />
    </div>
  );
}
