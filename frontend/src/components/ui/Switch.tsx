interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  description?: string;
  accent?: "emerald" | "amber" | "ink";
  disabled?: boolean;
}

export function Switch({
  checked,
  onChange,
  label,
  description,
  disabled = false,
}: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="group -mx-2.5 flex w-[calc(100%+1.25rem)] cursor-pointer select-none items-center justify-between gap-3 rounded-lg px-2.5 py-2 text-left transition-colors duration-100 hover:bg-zinc-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500/50 focus-visible:ring-offset-1 focus-visible:ring-offset-white disabled:cursor-not-allowed disabled:opacity-45 dark:hover:bg-white/[0.04] dark:focus-visible:ring-offset-zinc-950"
    >
      <span className="min-w-0 flex-1">
        <span
          className={`block text-[13px] font-medium leading-tight transition-colors duration-100 ${
            checked
              ? "text-zinc-900 dark:text-zinc-100"
              : "text-zinc-600 dark:text-zinc-400"
          }`}
        >
          {label}
        </span>
        {description && (
          <span className="mt-0.5 block text-[11px] leading-snug text-zinc-500">
            {description}
          </span>
        )}
      </span>

      <span
        aria-hidden="true"
        className={`relative inline-flex h-[18px] w-[32px] shrink-0 items-center rounded-full p-[2px] ring-1 ring-inset transition-colors duration-150 ${
          checked
            ? "bg-emerald-500 ring-emerald-400/30 dark:bg-emerald-500"
            : "bg-zinc-300 ring-black/5 dark:bg-zinc-800 dark:ring-white/10"
        }`}
      >
        <span
          className={`h-[14px] w-[14px] rounded-full bg-white shadow-[0_1px_2px_rgba(0,0,0,0.35)] transition-transform duration-150 ease-[cubic-bezier(0.16,1,0.3,1)] group-active:scale-95 ${
            checked ? "translate-x-[14px]" : "translate-x-0"
          }`}
        />
      </span>
    </button>
  );
}
