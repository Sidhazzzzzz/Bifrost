import { motion } from "motion/react";

interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  accent?: "emerald" | "amber" | "ink";
  disabled?: boolean;
}

const TRACK_ON: Record<NonNullable<SwitchProps["accent"]>, string> = {
  emerald: "bg-emerald-600 dark:bg-emerald-500 border-emerald-600 dark:border-emerald-500",
  amber: "bg-amber-500 border-amber-500",
  ink: "bg-action border-action",
};

const THUMB_ON: Record<NonNullable<SwitchProps["accent"]>, string> = {
  emerald: "bg-white",
  amber: "bg-white",
  ink: "bg-action-ink",
};

export function Switch({
  checked,
  onChange,
  label,
  accent = "ink",
  disabled = false,
}: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="group inline-flex items-center gap-2 rounded-md px-1 py-0.5 text-[11px] font-medium text-ink-muted transition-colors hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong disabled:cursor-not-allowed disabled:opacity-45 select-none"
    >
      <span
        className={`relative inline-flex h-[18px] w-8 shrink-0 items-center rounded-full border p-[2px] transition-colors duration-150 ${
          checked
            ? TRACK_ON[accent]
            : "border-hairline-strong bg-subtle"
        }`}
      >
        <motion.span
          layout
          animate={{ x: checked ? 14 : 0 }}
          transition={{ type: "spring", stiffness: 500, damping: 32 }}
          className={`h-3 w-3 rounded-full shadow-sm ${
            checked ? THUMB_ON[accent] : "bg-ink-faint group-hover:bg-ink-muted"
          }`}
        />
      </span>
      <span className={checked ? "text-ink" : "text-ink-muted"}>{label}</span>
    </button>
  );
}
