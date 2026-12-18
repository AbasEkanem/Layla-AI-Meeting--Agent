"use client";

import { useState } from "react";
import Shell, { type ShellUser } from "@/components/Shell";
import Console from "@/components/operator/Console";
import MeetingChat from "@/components/operator/MeetingChat";

type Tab = "chat" | "pipeline";

/**
 * The Operator workspace:
 *   • Chat UI — Ask questions grounded in meeting transcripts, action items, and live tools.
 *   • Operator Pipeline — The end-to-end DAG execution console (Capture → Ivy → Resolve → Milo → Gate → Fanout → Close).
 *
 * BOTH views remain mounted and are toggled with `hidden` so that active SSE streams,
 * pipeline progress, and chat threads are never dropped during navigation.
 */
export default function OperatorClient({ user }: { user: ShellUser }) {
  const [tab, setTab] = useState<Tab>("chat");
  const [chatKey, setChatKey] = useState(0);

  const handleNewChat = () => {
    setChatKey((k) => k + 1);
  };

  return (
    <Shell tab={tab} onTabChange={setTab} onNewChat={handleNewChat} user={user}>
      {/* ── Chat UI View ────────────────────────────────────────────── */}
      <div
        role="tabpanel"
        id="panel-chat"
        aria-labelledby="tab-chat"
        className={`flex min-h-0 flex-1 flex-col ${tab !== "chat" ? "hidden" : ""}`}
      >
        <MeetingChat key={chatKey} />
      </div>

      {/* ── Operator Pipeline View ──────────────────────────────────── */}
      <div
        role="tabpanel"
        id="panel-pipeline"
        aria-labelledby="tab-pipeline"
        className={`min-h-0 flex-1 overflow-y-auto ${tab !== "pipeline" ? "hidden" : ""}`}
      >
        <div className="mx-auto w-full max-w-[1140px] px-4 pb-12 pt-6 sm:px-6">
          <Console />
        </div>
      </div>
    </Shell>
  );
}
