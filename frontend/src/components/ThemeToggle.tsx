import type { MouseEvent } from "react";
import { Moon, Sun } from "lucide-react";
import { motion } from "motion/react";
import { useTheme, type Theme } from "../lib/theme";

interface ThemeToggleProps {
  compact?: boolean;
  layoutId?: string;
}

const OPTIONS: Array<{ id: Theme; label: string; Icon: typeof Moon }> = [
  { id: "dark", label: "Dark", Icon: Moon },
  { id: "light", label: "Light", Icon: Sun },
];

export function ThemeToggle({ compact = false, layoutId = "theme-pill" }: ThemeToggleProps) {
  const { theme, toggleTheme } = useTheme();
  const isDark = theme === "dark";

  if (compact) {
    return (
      <motion.button
        type="button"
        whileTap={{ scale: 0.94 }}
        onClick={(e) => toggleTheme(e)}
        className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-hairline bg-surface text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink"
        aria-label={`Switch to ${isDark ? "light" : "dark"} theme`}
        title={`Switch to ${isDark ? "light" : "dark"} theme`}
      >
        {isDark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
      </motion.button>
    );
  }

  const handleSelect = (target: Theme, event: MouseEvent<HTMLButtonElement>) => {
    if (target === theme) return;
    toggleTheme(event);
  };

  return (
    <div
      role="group"
      aria-label="Color theme"
      className="grid grid-cols-2 rounded-full border border-hairline bg-canvas p-0.5"
    >
      {OPTIONS.map(({ id, label, Icon }) => {
        const active = theme === id;
        return (
          <button
            key={id}
            type="button"
            aria-pressed={active}
            onClick={(e) => handleSelect(id, e)}
            className={`relative inline-flex items-center justify-center gap-1.5 rounded-full px-2 py-1 font-mono text-[11px] font-medium transition-colors ${
              active ? "text-ink" : "text-ink-faint hover:text-ink-muted"
            }`}
          >
            {active && (
              <motion.span
                layoutId={layoutId}
                transition={{ type: "spring", stiffness: 520, damping: 38, mass: 0.7 }}
                className="absolute inset-0 rounded-full border border-hairline bg-surface shadow-sm"
              />
            )}
            <Icon className="relative z-10 h-3 w-3" />
            <span className="relative z-10">{label}</span>
          </button>
        );
      })}
    </div>
  );
}
