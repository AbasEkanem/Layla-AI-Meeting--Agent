"use client";

import { useRef, useState } from "react";

export default function Composer({
  onSubmit,
  busy,
}: {
  onSubmit: (text: string) => void;
  busy?: boolean;
}) {
  const [value, setValue] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  const ready = value.trim().length > 0 && !busy;

  const submit = () => {
    if (!ready) return;
    onSubmit(value.trim());
    setValue("");
    if (ref.current) {
      ref.current.style.height = "auto";
    }
  };

  return (
    <div
      className={`
        relative flex flex-col gap-0
        rounded-2xl border transition-all duration-200
        bg-[#0c101d] border-[#1a2236]
        shadow-[0_8px_32px_-4px_rgba(0,0,0,0.6)]
        w-full max-w-[700px]
        ${busy
          ? "opacity-80"
          : "focus-within:border-[#2b3956] focus-within:shadow-[0_8px_36px_-4px_rgba(37,99,235,0.18),0_0_0_1px_rgba(37,99,235,0.3)]"
        }
      `}
    >
      {/* Textarea */}
      <textarea
        ref={ref}
        value={value}
        rows={1}
        placeholder="Write your message..."
        aria-label="Write your message"
        disabled={busy}
        onChange={(e) => {
          setValue(e.target.value);
          e.currentTarget.style.height = "auto";
          e.currentTarget.style.height = `${Math.min(e.currentTarget.scrollHeight, 180)}px`;
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            submit();
          }
        }}
        className="
          block w-full resize-none bg-transparent
          px-5 pt-4 pb-2
          text-[14.5px] leading-[1.55] text-[#f1f5f9]
          outline-none
          placeholder:text-[#5a6782]
          disabled:opacity-60
          min-h-[52px] max-h-[180px]
        "
      />

      {/* Controls row */}
      <div className="flex items-center justify-between px-4 pb-3 pt-1">
        <div className="flex items-center gap-2.5">
          {/* Add button (+) */}
          <button
            type="button"
            aria-label="Add attachment"
            className="grid h-6 w-6 place-items-center rounded-md text-[#717b94] transition-colors hover:text-[#f8fafc]"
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

          {/* Model selector: Default */}
          <button
            type="button"
            className="flex items-center gap-1.5 rounded-md px-2 py-1 text-[13.5px] font-medium text-[#e2e8f0] hover:bg-white/5 transition-colors"
          >
            <span className="text-[#38bdf8] flex items-center">
              <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor">
                <path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1 15h-2v-6h2v6zm0-8h-2V7h2v2z" />
              </svg>
            </span>
            <span>Default</span>
            <svg
              className="text-[#717b94] ml-0.5"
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

        {/* Send button (↑) */}
        <button
          type="button"
          onClick={submit}
          disabled={!ready}
          aria-label="Send message"
          className={`
            grid h-8 w-8 place-items-center rounded-full
            transition-all duration-150
            ${ready
              ? "bg-[#2563eb] text-white shadow-[0_2px_10px_rgba(37,99,235,0.4)] hover:bg-[#1d4ed8] hover:scale-105 active:scale-95"
              : "bg-[#151a2b] text-[#5a6782] cursor-not-allowed opacity-60"
            }
          `}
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
      </div>
    </div>
  );
}
