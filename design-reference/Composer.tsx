"use client";
import { useRef, useState } from "react";

export default function Composer({ onSubmit, busy }: { onSubmit: (text: string) => void; busy?: boolean }) {
  const [value, setValue] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  const ready = value.trim().length > 0 && !busy;

  const submit = () => {
    if (!ready) return;
    onSubmit(value.trim());
    setValue("");
    if (ref.current) ref.current.style.height = "";
  };

  return (
    <div className="rounded-3xl bg-panel px-6 pb-4 pt-5 transition-colors focus-within:bg-raised/60">
      <textarea
        ref={ref}
        value={value}
        rows={1}
        placeholder="Ask layla about the meeting"
        aria-label="Ask layla about the meeting"
        onChange={(e) => {
          setValue(e.target.value);
          e.currentTarget.style.height = "auto";
          e.currentTarget.style.height = Math.min(e.currentTarget.scrollHeight, 200) + "px";
        }}
        onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }}
        className="block max-h-[200px] min-h-[28px] w-full resize-none bg-transparent text-[17px] leading-7 text-ink outline-none placeholder:text-faint"
      />
      <div className="mt-4 flex items-center gap-2">
        <button aria-label="Attach a file" className="grid h-9 w-9 place-items-center rounded-full text-mute transition-colors hover:bg-raised hover:text-ink">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"><path d="M12 5v14M5 12h14" /></svg>
        </button>
        <button className="flex h-9 items-center gap-2 rounded-full px-3 text-[15px] font-medium text-ink transition-colors hover:bg-raised">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="#58b0ee"><path d="M3 3c5 0 8 3 8 8-5 0-8-3-8-8zM21 3c0 5-3 8-8 8 0-5 3-8 8-8zM3 21c0-5 3-8 8-8 0 5-3 8-8 8zM21 21c-5 0-8-3-8-8 5 0 8 3 8 8z" /></svg>
          Fast
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" className="text-faint"><path d="M6 9l6 6 6-6" /></svg>
        </button>
        <button onClick={submit} disabled={!ready} aria-label="Send"
          className="ml-auto grid h-9 w-9 place-items-center rounded-full bg-raised text-faint transition-colors enabled:bg-accent enabled:text-white enabled:hover:brightness-110">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="M12 19V5M5 12l7-7 7 7" /></svg>
        </button>
      </div>
    </div>
  );
}
