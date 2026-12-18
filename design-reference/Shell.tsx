"use client";
import { useState } from "react";
import ThemeToggle from "./ThemeToggle";

const recents = ["Acme weekly sync", "OAuth fix review", "Q4 roadmap planning", "Onboarding retro"];

const Icon = ({ d }: { d: string }) => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d={d} /></svg>
);
const PANEL = "M4 5h16v14H4zM9 5v14";

export default function Shell({ children }: { children: React.ReactNode }) {
  const [open, setOpen] = useState(false);       // mobile drawer
  const [collapsed, setCollapsed] = useState(false); // desktop
  const [active, setActive] = useState(0);

  const closeAll = () => { setOpen(false); setCollapsed(true); };

  return (
    <div className="min-h-screen">
      {open && <div className="fixed inset-0 z-30 bg-black/50 md:hidden" onClick={() => setOpen(false)} />}

      <aside className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col bg-side px-3 pb-3 pt-4 transition-transform duration-200 ${open ? "translate-x-0" : "-translate-x-full"} ${collapsed ? "md:-translate-x-full" : "md:translate-x-0"}`}>
        <div className="flex items-center justify-between px-2">
          <div className="flex items-center gap-2.5">
            <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="rgb(var(--accent))" strokeWidth="1.6" strokeLinecap="round"><circle cx="6" cy="6" r="2" /><circle cx="18" cy="6" r="2" /><circle cx="12" cy="12" r="2" /><circle cx="6" cy="18" r="2" /><circle cx="18" cy="18" r="2" /><path d="M7.5 7.5l3 3M16.5 7.5l-3 3M7.5 16.5l3-3M16.5 16.5l-3-3" /></svg>
            <span className="text-[17px] font-semibold tracking-tight text-ink">Layla</span>
            <span className="rounded-md bg-raised px-1.5 py-0.5 text-xs text-mute">Operator</span>
          </div>
          <button onClick={closeAll} aria-label="Close sidebar" className="grid h-8 w-8 place-items-center rounded-lg text-mute transition-colors hover:bg-raised hover:text-ink"><Icon d={PANEL} /></button>
        </div>

        <button className="mt-5 flex items-center gap-3 rounded-xl px-3 py-2.5 text-[15px] font-medium text-ink transition-colors hover:bg-raised">
          <Icon d="M12 5v14M5 12h14" /> New chat
        </button>

        <p className="mb-1 mt-6 px-3 text-sm text-faint">Recent meetings</p>
        <nav className="flex-1 space-y-0.5 overflow-y-auto">
          {recents.map((r, i) => (
            <button key={r} onClick={() => setActive(i)}
              className={`block w-full truncate rounded-xl px-3 py-2 text-left text-[15px] transition-colors ${active === i ? "bg-raised text-ink" : "text-mute hover:bg-raised/60 hover:text-ink"}`}>
              {r}
            </button>
          ))}
        </nav>

        <div className="flex items-center gap-3 rounded-xl px-2 py-2">
          <span className="grid h-8 w-8 place-items-center rounded-full bg-accent/15 text-sm font-medium text-accent">L</span>
          <span className="text-[15px] text-ink">Layla AI</span>
          <button className="ml-auto rounded-lg px-2 py-1 text-sm text-mute transition-colors hover:bg-raised hover:text-ink">Sign out</button>
        </div>
      </aside>

      <div className={`flex min-h-screen flex-col transition-[padding] duration-200 ${collapsed ? "md:pl-0" : "md:pl-64"}`}>
        <header className="flex h-14 items-center justify-between px-3">
          <div>
            <button onClick={() => setOpen(true)} aria-label="Open sidebar" className="grid h-9 w-9 place-items-center rounded-lg text-mute transition-colors hover:bg-raised hover:text-ink md:hidden"><Icon d={PANEL} /></button>
            {collapsed && <button onClick={() => setCollapsed(false)} aria-label="Open sidebar" className="hidden h-9 w-9 place-items-center rounded-lg text-mute transition-colors hover:bg-raised hover:text-ink md:grid"><Icon d={PANEL} /></button>}
          </div>
          <ThemeToggle />
        </header>
        <main className="flex min-h-0 flex-1 flex-col">{children}</main>
      </div>
    </div>
  );
}
