export function formatUsd(value: number, digits = 4): string {
  if (!Number.isFinite(value)) return "$0.0000";
  if (value === 0) return digits <= 2 ? "$0.00" : `$${(0).toFixed(digits)}`;
  if (value > 0 && value < 0.0001) return "<$0.0001";
  return `$${value.toFixed(digits)}`;
}

/**
 * Dynamic USD formatter for chart Y-axes so sub-cent savings (e.g. $0.0018, $0.0004)
 * never collapse into repeated "$0.00" ticks.
 */
export function formatUsdAxis(value: number, maxValue?: number): string {
  if (!Number.isFinite(value) || value === 0) return "$0";
  const ref = maxValue && maxValue > 0 ? maxValue : Math.abs(value);
  if (ref < 0.001) return `$${value.toFixed(5)}`;
  if (ref < 0.01) return `$${value.toFixed(4)}`;
  if (ref < 0.1) return `$${value.toFixed(3)}`;
  if (ref < 10) return `$${value.toFixed(2)}`;
  return `$${value.toFixed(0)}`;
}

export function formatMs(value: number): string {
  if (!Number.isFinite(value)) return "0.0 ms";
  if (value >= 1000) return `${(value / 1000).toFixed(2)} s`;
  return `${value.toFixed(1)} ms`;
}

export function formatPct(value: number, digits = 1): string {
  if (!Number.isFinite(value)) return "0.0%";
  return `${value.toFixed(digits)}%`;
}

export function formatNumber(value: number): string {
  if (!Number.isFinite(value)) return "0";
  return new Intl.NumberFormat("en-US").format(Math.round(value));
}

export function formatBytes(bytes?: number): string {
  if (!bytes || !Number.isFinite(bytes)) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatDateTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  return d.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function formatShortDate(isoDate: string): string {
  const parts = isoDate.split("-");
  if (parts.length !== 3) return isoDate;
  return `${parts[1]}/${parts[2]}`;
}

export function formatRelativeTime(iso: string | null): string {
  if (!iso) return "—";
  const ts = new Date(iso).getTime();
  if (Number.isNaN(ts)) return "—";
  const diffSec = Math.round((Date.now() - ts) / 1000);
  if (diffSec < 5) return "just now";
  if (diffSec < 60) return `${diffSec}s ago`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.floor(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.floor(diffHr / 24);
  if (diffDay < 30) return `${diffDay}d ago`;
  return formatShortDate(iso.slice(0, 10));
}

export function shortTraceId(id: string): string {
  return id.length > 10 ? id.slice(0, 10) : id;
}
