import type { ReactNode } from "react";

type BadgeVariant = "emerald" | "amber" | "rose" | "neutral" | "contrast";

const STYLES: Record<BadgeVariant, string> = {
  emerald:
    "bg-emerald-500/10 text-emerald-600 ring-emerald-500/20 dark:text-emerald-400",
  amber:
    "bg-amber-500/10 text-amber-700 ring-amber-500/20 dark:text-amber-400",
  rose:
    "bg-rose-500/10 text-rose-700 ring-rose-500/20 dark:text-rose-400",
  neutral:
    "bg-zinc-100 text-zinc-700 ring-zinc-200/80 dark:bg-white/[0.06] dark:text-zinc-300 dark:ring-white/[0.08]",
  contrast:
    "bg-action text-action-ink ring-transparent",
};

interface BadgeProps {
  variant?: BadgeVariant;
  children: ReactNode;
  className?: string;
}

export function Badge({ variant = "neutral", children, className = "" }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-md px-1.5 py-0.5 text-[11px] font-medium leading-none tracking-tight ring-1 ring-inset ${STYLES[variant]} ${className}`}
    >
      {children}
    </span>
  );
}

export function CacheBadge({ status }: { status: string | null }) {
  if (!status) return <Badge variant="neutral">—</Badge>;
  if (status === "L1_EXACT") return <Badge variant="emerald">L1_EXACT</Badge>;
  if (status === "L2_SEMANTIC") return <Badge variant="emerald">L2_SEMANTIC</Badge>;
  if (status === "BYPASS") return <Badge variant="amber">BYPASS</Badge>;
  return <Badge variant="neutral">{status}</Badge>;
}
