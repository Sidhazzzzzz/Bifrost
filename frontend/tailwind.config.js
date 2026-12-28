/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "var(--bg-canvas)",
        surface: "var(--bg-surface)",
        subtle: "var(--bg-subtle)",
        hairline: "var(--border-hairline)",
        "hairline-strong": "var(--border-strong)",
        ink: "var(--text-primary)",
        "ink-muted": "var(--text-muted)",
        "ink-faint": "var(--text-faint)",
        action: "var(--action-bg)",
        "action-ink": "var(--action-fg)",
        "action-hover": "var(--action-hover)",
        positive: "var(--semantic-positive)",
        "positive-soft": "var(--semantic-positive-soft)",
        warning: "var(--semantic-warning)",
        danger: "var(--semantic-danger)",
      },
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "BlinkMacSystemFont",
          "sans-serif",
        ],
        mono: [
          "JetBrains Mono",
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Monaco",
          "Consolas",
          "monospace",
        ],
      },
    },
  },
  plugins: [],
};
