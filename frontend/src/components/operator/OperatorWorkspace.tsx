"use client";

import { useState } from "react";
import MeetingChat from "./MeetingChat";
import Console from "./Console";
import styles from "./workspace.module.css";

type Tab = "chat" | "pipeline";

/**
 * The post-login operator workspace: two views under a tab strip.
 *
 *   • Chat — the main aim: ask questions grounded in the meeting transcript.
 *   • Pipeline run — the existing end-to-end run console.
 *
 * BOTH are mounted at once and toggled with `hidden`, never conditionally
 * unmounted. Unmounting Console mid-run would abort its in-flight SSE reader and
 * wipe run state (steps, gate, results); keeping it mounted lets the operator
 * flip to Chat and back while a run holds at the gate without losing anything.
 * Chat is the default tab.
 */
export default function OperatorWorkspace() {
  const [tab, setTab] = useState<Tab>("chat");
  return (
    <div className={styles.workspace}>
      <div className={styles.tabs} role="tablist" aria-label="Operator views">
        <button
          type="button"
          role="tab"
          id="tab-chat"
          aria-selected={tab === "chat"}
          aria-controls="panel-chat"
          className={`${styles.tab} ${tab === "chat" ? styles.tabActive : ""}`}
          onClick={() => setTab("chat")}
        >
          Chat
        </button>
        <button
          type="button"
          role="tab"
          id="tab-pipeline"
          aria-selected={tab === "pipeline"}
          aria-controls="panel-pipeline"
          className={`${styles.tab} ${tab === "pipeline" ? styles.tabActive : ""}`}
          onClick={() => setTab("pipeline")}
        >
          Pipeline run
        </button>
      </div>

      <div
        role="tabpanel"
        id="panel-chat"
        aria-labelledby="tab-chat"
        hidden={tab !== "chat"}
      >
        <MeetingChat />
      </div>
      <div
        role="tabpanel"
        id="panel-pipeline"
        aria-labelledby="tab-pipeline"
        hidden={tab !== "pipeline"}
      >
        <Console />
      </div>
    </div>
  );
}
