import type { ReactNode } from "react";

const S = { width: 28, height: 28, viewBox: "0 0 24 24" } as const;

export const tools: { name: string; icon: ReactNode }[] = [
  { name: "Gmail", icon: (<svg {...S}><path d="M3 7l9 6 9-6v10H3z" fill="#c5463d" /><path d="M3 7l9 6 9-6" stroke="#2b3a8c" strokeWidth="2" fill="none" /></svg>) },
  { name: "Calendar", icon: (<svg {...S}><rect x="3" y="3" width="18" height="18" rx="3" fill="#4285f4" /><rect x="7" y="8" width="10" height="9" rx="1" fill="#fff" /></svg>) },
  { name: "Sheets", icon: (<svg {...S}><path d="M6 2h8l5 5v15H6z" fill="#23a566" /><path d="M9 11h7M9 14h7M9 17h7" stroke="#fff" strokeWidth="1.4" /></svg>) },
  { name: "Docs", icon: (<svg {...S}><path d="M6 2h8l5 5v15H6z" fill="#4a86e8" /><path d="M9 12h7M9 15h7M9 18h5" stroke="#fff" strokeWidth="1.4" /></svg>) },
  { name: "BigQuery", icon: (<svg {...S} fill="none" stroke="#5b8ff0" strokeWidth="2"><circle cx="11" cy="11" r="7" /><path d="M16 16l5 5" /></svg>) },
  { name: "Slack", icon: (<svg {...S}><rect x="3" y="9" width="8" height="3" rx="1.5" fill="#36c5f0" /><rect x="13" y="12" width="8" height="3" rx="1.5" fill="#ecb22e" /><rect x="9" y="3" width="3" height="8" rx="1.5" fill="#2eb67d" /><rect x="12" y="13" width="3" height="8" rx="1.5" fill="#e01e5a" /></svg>) },
  { name: "Linear", icon: (<svg {...S}><circle cx="12" cy="12" r="9" fill="#e8e8f0" /><path d="M5 14l5 5M5 10l9 9M8 6l10 10" stroke="#17151f" strokeWidth="1.4" /></svg>) },
  { name: "Hourglass", icon: (<svg {...S} fill="none" stroke="#3a50e0" strokeWidth="2"><path d="M5 3h14M5 21h14M5 3l14 18M19 3L5 21" /></svg>) },
  { name: "Router", icon: (<svg {...S}><rect x="2" y="2" width="20" height="20" rx="4" fill="#e8e8f0" /><path d="M8 17V8M8 12h8M16 12l-2-2M16 12l-2 2" stroke="#17151f" strokeWidth="1.8" fill="none" /></svg>) },
];
