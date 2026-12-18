"use client";
import { useEffect, useRef, useState } from "react";
import Shell from "@/components/Shell";
import Composer from "@/components/Composer";
import Marquee from "@/components/Marquee";
import { tools } from "@/components/ToolIcons";
import { askLayla } from "@/lib/layla";

type Msg = { id: number; role: "user" | "layla"; text: string };
const tabs = ["Chat", "Pipeline run"] as const;

export default function OperatorPage() {
  const [tab, setTab] = useState<(typeof tabs)[number]>("Chat");
  const [messages, setMessages] = useState<Msg[]>([]);
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);

  async function send(text: string) {
    setMessages((m) => [...m, { id: Date.now(), role: "user", text }]);
    setBusy(true);
    const answer = await askLayla(text);
    setMessages((m) => [...m, { id: Date.now() + 1, role: "layla", text: answer }]);
    setBusy(false);
  }

  const empty = messages.length === 0;

  return (
    <Shell>
      <div className="flex justify-center pb-2">
        <div role="tablist" className="flex gap-1 rounded-full bg-panel p-1">
          {tabs.map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
              className={`rounded-full px-5 py-2 text-sm font-medium transition-colors ${tab === t ? "bg-raised text-ink" : "text-mute hover:text-ink"}`}>
              {t}
            </button>
          ))}
        </div>
      </div>

      {tab === "Pipeline run" ? (
        <p className="m-auto text-mute">No pipeline runs for this meeting yet.</p>
      ) : empty ? (
        <div className="m-auto w-full max-w-[880px] px-5 pb-24">
          <h1 className="text-center text-[32px] font-medium tracking-tight">Ask layla about the meeting</h1>
          <p className="mx-auto mt-3 max-w-md text-center text-[15px] leading-6 text-mute">
            Search what was said, decided or assigned in this meeting’s transcript.
          </p>
          <div className="my-9"><Marquee>{tools.map((t) => <span key={t.name} title={t.name} className="shrink-0 opacity-90">{t.icon}</span>)}</Marquee></div>
          <Composer onSubmit={send} busy={busy} />
        </div>
      ) : (
        <>
          <div className="min-h-0 flex-1 overflow-y-auto px-5">
            <div className="mx-auto flex max-w-[780px] flex-col gap-5 py-6">
              {messages.map((m) => (
                <div key={m.id} className={m.role === "user" ? "max-w-[85%] self-end rounded-2xl bg-raised px-4 py-3 text-[16px] leading-7" : "max-w-[85%] self-start text-[16px] leading-7 text-ink/90"}>
                  {m.text}
                </div>
              ))}
              {busy && <p className="text-mute">Searching the transcript…</p>}
              <div ref={end} />
            </div>
          </div>
          <div className="px-5 pb-6"><div className="mx-auto max-w-[780px]"><Composer onSubmit={send} busy={busy} /></div></div>
        </>
      )}
    </Shell>
  );
}
