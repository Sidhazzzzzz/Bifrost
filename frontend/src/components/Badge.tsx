import type { ReactNode } from "react";

type BadgeVariant = "emerald" | "amber" | "rose" | "neutral" | "contrast";

const STYLES: Record<BadgeVariant, string> = {
  emerald:
    "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 dark:border-emerald-500/25 dark:bg-emerald-500/10 dark:text-emerald-400",
  amber:
    "border-amber-600/25 bg-amber-600/10 text-amber-700 dark:border-amber-500/25 dark:bg-amber-500/10 dark:text-amber-400",
  rose:
    "border-rose-600/25 bg-rose-600/10 text-rose-700 dark:border-rose-500/25 dark:bg-rose-500/10 dark:text-rose-400",
  neutral: "border-hairline bg-subtle text-ink-muted",
  contrast: "border-action bg-action text-action-ink",
};

interface BadgeProps {
  variant?: BadgeVariant;
  children: ReactNode;
  className?: string;
}

export function Badge({ variant = "neutral", children, className = "" }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded border px-1.5 py-0.5 font-mono text-[10px] font-medium leading-none tracking-tight ${STYLES[variant]} ${className}`}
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
