import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";

export interface SelectOption<T extends string = string> {
  value: T;
  label: string;
  badge?: string;
  badgeTone?: "emerald" | "amber" | "neutral";
  hint?: string;
}

interface SelectProps<T extends string = string> {
  value: T;
  onChange: (value: T) => void;
  options: SelectOption<T>[];
  ariaLabel?: string;
  className?: string;
  menuClassName?: string;
  compact?: boolean;
  placement?: "bottom" | "top";
}

const BADGE_CLASSES: Record<NonNullable<SelectOption["badgeTone"]>, string> = {
  emerald:
    "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 dark:border-emerald-500/25 dark:bg-emerald-500/10 dark:text-emerald-400",
  amber:
    "border-amber-600/25 bg-amber-600/10 text-amber-700 dark:border-amber-500/25 dark:bg-amber-500/10 dark:text-amber-400",
  neutral: "border-hairline bg-subtle text-ink-muted",
};

export function Select<T extends string = string>({
  value,
  onChange,
  options,
  ariaLabel,
  className = "",
  menuClassName = "w-72",
  compact = false,
  placement = "bottom",
}: SelectProps<T>) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const selected = options.find((o) => o.value === value) ?? options[0];

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div ref={rootRef} className={`relative inline-block ${className}`}>
      <motion.button
        type="button"
        whileTap={{ scale: 0.98 }}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex w-full items-center justify-between gap-2 rounded-md border border-hairline bg-canvas font-mono text-xs text-ink transition-colors hover:border-hairline-strong focus:outline-none focus-visible:border-hairline-strong focus-visible:ring-1 focus-visible:ring-hairline-strong ${
          compact ? "px-2.5 py-1" : "px-2.5 py-1.5"
        }`}
      >
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate font-medium">{selected?.label}</span>
          {selected?.badge && !compact && (
            <span
              className={`hidden rounded border px-1.5 py-0.5 text-[10px] leading-none sm:inline-flex ${
                BADGE_CLASSES[selected.badgeTone ?? "neutral"]
              }`}
            >
              {selected.badge}
            </span>
          )}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-ink-faint transition-transform duration-150 ${
            open ? "rotate-180 text-ink" : ""
          }`}
        />
      </motion.button>

      <AnimatePresence>
        {open && (
          <motion.ul
            role="listbox"
            initial={{ opacity: 0, y: placement === "top" ? -4 : 4, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: placement === "top" ? -3 : 3, scale: 0.98 }}
            transition={{ duration: 0.14, ease: [0.22, 1, 0.36, 1] }}
            style={{ transformOrigin: placement === "top" ? "bottom left" : "top left" }}
            className={`absolute left-0 z-40 max-w-[calc(100vw-2rem)] overflow-hidden rounded-md border border-hairline-strong bg-surface p-1 shadow-lg shadow-black/15 dark:shadow-black/50 ${
              placement === "top" ? "bottom-full mb-1.5" : "mt-1.5"
            } ${menuClassName}`}
          >
            {options.map((opt) => {
              const active = opt.value === value;
              return (
                <li key={opt.value} role="option" aria-selected={active}>
                  <button
                    type="button"
                    onClick={() => {
                      onChange(opt.value);
                      setOpen(false);
                    }}
                    className={`flex w-full items-start justify-between gap-2 rounded px-2 py-1.5 text-left transition-colors ${
                      active ? "bg-subtle text-ink" : "text-ink-muted hover:bg-subtle/70 hover:text-ink"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate font-mono text-xs font-medium text-ink">
                          {opt.label}
                        </span>
                        {opt.badge && (
                          <span
                            className={`rounded border px-1 py-0.5 font-mono text-[9px] font-medium leading-none ${
                              BADGE_CLASSES[opt.badgeTone ?? "neutral"]
                            }`}
                          >
                            {opt.badge}
                          </span>
                        )}
                      </div>
                      {opt.hint && (
                        <div className="mt-0.5 font-mono text-[10px] text-ink-faint">
                          {opt.hint}
                        </div>
                      )}
                    </div>
                    <Check
                      className={`mt-0.5 h-3.5 w-3.5 shrink-0 text-positive transition-opacity ${
                        active ? "opacity-100" : "opacity-0"
                      }`}
                    />
                  </button>
                </li>
              );
            })}
          </motion.ul>
        )}
      </AnimatePresence>
    </div>
  );
}
