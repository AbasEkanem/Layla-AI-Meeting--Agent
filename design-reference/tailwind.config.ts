import type { Config } from "tailwindcss";

const token = (name: string) => `rgb(var(--${name}) / <alpha-value>)`;

const config: Config = {
  darkMode: "class",
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        bg: token("bg"),         // page
        side: token("side"),     // sidebar
        panel: token("panel"),   // composer, cards
        raised: token("raised"), // hover / selected / pills
        ink: token("ink"),
        mute: token("mute"),
        faint: token("faint"),
        accent: token("accent"),
      },
      fontFamily: { sans: ["var(--font-inter)", "system-ui", "sans-serif"] },
      keyframes: {
        marquee: { from: { transform: "translateX(0)" }, to: { transform: "translateX(-100%)" } },
      },
      animation: { marquee: "marquee 40s linear infinite" },
    },
  },
  plugins: [],
};
export default config;
