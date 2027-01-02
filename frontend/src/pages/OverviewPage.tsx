import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowRight, HelpCircle, Loader2, RefreshCw, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  getOverview,
  getTimeseries,
  isNetworkOrColdStartError,
  type GatewayState,
  type OverviewMetrics,
  type SystemStatus,
  type TimeseriesResponse,
} from "../lib/api";
import {
  formatBytes,
  formatMs,
  formatNumber,
  formatPct,
  formatShortDate,
  formatUsd,
  formatUsdAxis,
} from "../lib/format";
import { useTheme } from "../lib/theme";
import { useToast } from "../components/Toast";
import { Badge } from "../components/Badge";

interface OverviewPageProps {
  status: SystemStatus | null;
  gatewayState: GatewayState;
  statusError: string | null;
  gatewayOnlineTick: number;
  onGatewayUnreachable: () => void;
  onRetryGateway: () => void;
  onOpenPlayground: () => void;
  onOpenGuide: () => void;
}

const DAY_OPTIONS = [7, 14, 30] as const;

const staggerRow = {
  hidden: { opacity: 0 },
  visible: {
    opacity: 1,
    transition: { staggerChildren: 0.04 },
  },
};

const staggerItem = {
  hidden: { opacity: 0, y: 6 },
  visible: {
    opacity: 1,
    y: 0,
    transition: { duration: 0.2, ease: [0.22, 1, 0.36, 1] as const },
  },
};

export function OverviewPage({
  status,
  gatewayState,
  statusError,
  gatewayOnlineTick,
  onGatewayUnreachable,
  onRetryGateway,
  onOpenPlayground,
  onOpenGuide,
}: OverviewPageProps) {
  const { theme } = useTheme();
  const { toast } = useToast();
  const [days, setDays] = useState<number>(7);
  const [overview, setOverview] = useState<OverviewMetrics | null>(null);
  const [timeseries, setTimeseries] = useState<TimeseriesResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [isColdStartError, setIsColdStartError] = useState<boolean>(false);
  const [bannerOpen, setBannerOpen] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("bifrost_banner_collapsed") !== "1";
    } catch {
      return true;
    }
  });
  const lastOnlineTickRef = useRef<number>(gatewayOnlineTick);

  const dismissBanner = () => {
    setBannerOpen(false);
    try {
      window.localStorage.setItem("bifrost_banner_collapsed", "1");
    } catch {
      // Ignore storage errors.
    }
  };

  const load = useCallback(
    async (notify = false) => {
      setLoading(true);
      setError(null);
      setIsColdStartError(false);
      try {
        const [ov, ts] = await Promise.all([getOverview(days), getTimeseries(days)]);
        setOverview(ov);
        setTimeseries(ts);
        if (notify) toast("Telemetry refreshed", "success");
      } catch (err) {
        const message = err instanceof Error ? err.message : "Failed to load metrics";
        const coldStart = isNetworkOrColdStartError(err);
        setError(message);
        setIsColdStartError(coldStart);
        if (coldStart) {
          onGatewayUnreachable();
        } else if (notify) {
          toast(message, "error");
        }
      } finally {
        setLoading(false);
      }
    },
    [days, onGatewayUnreachable, toast]
  );

  useEffect(() => {
    void load(false);
  }, [load]);

  // Automatically re-fetch telemetry once the gateway finishes waking up.
  useEffect(() => {
    if (gatewayOnlineTick > lastOnlineTickRef.current) {
      lastOnlineTickRef.current = gatewayOnlineTick;
      void load(false);
    }
  }, [gatewayOnlineTick, load]);

  const isDark = theme === "dark";
  const palette = useMemo(
    () => ({
      grid: isDark ? "#27272a" : "#e4e4e7",
      axis: isDark ? "#a1a1aa" : "#71717a",
      linePrimary: isDark ? "#fafafa" : "#09090b",
      positive: isDark ? "#10b981" : "#059669",
      tooltipBg: isDark ? "#111113" : "#ffffff",
      tooltipBorder: isDark ? "#27272a" : "#e4e4e7",
      tooltipText: isDark ? "#fafafa" : "#09090b",
      barCache: isDark ? "rgba(16, 185, 129, 0.72)" : "rgba(5, 150, 105, 0.78)",
    }),
    [isDark]
  );

  const routing = overview?.routing_breakdown ?? {
    fast: 0,
    frontier: 0,
    escalated: 0,
    cached: 0,
  };
  const routingTotal = routing.fast + routing.frontier + routing.escalated + routing.cached;
  const routingSegments = [
    { key: "cached", label: "Cached", count: routing.cached, color: "bg-emerald-500" },
    { key: "fast", label: "Fast", count: routing.fast, color: "bg-zinc-500 dark:bg-zinc-400" },
    {
      key: "frontier",
      label: "Frontier",
      count: routing.frontier,
      color: "bg-zinc-900 dark:bg-zinc-100",
    },
    { key: "escalated", label: "Escalated", count: routing.escalated, color: "bg-amber-500" },
  ];

  const chartData = useMemo(
    () =>
      timeseries?.series.map((p) => ({
        ...p,
        label: formatShortDate(p.date),
      })) ?? [],
    [timeseries]
  );

  const maxSavedUsd = useMemo(
    () => chartData.reduce((acc, p) => Math.max(acc, p.cost_saved_usd || 0), 0),
    [chartData]
  );

  const meta = status?.router_meta ?? null;
  const showWakingBanner =
    gatewayState === "waking" || (isColdStartError && gatewayState === "checking");
  const showOfflineBanner =
    !showWakingBanner &&
    (gatewayState === "offline" || Boolean(error && !isColdStartError));
  const offlineMessage =
    gatewayState === "offline"
      ? statusError || (isColdStartError ? "Gateway did not respond after 90s." : error)
      : error;
  const hasCostReduction = (overview?.cost_reduction_pct ?? 0) > 0;
  const hasCostSaved = (overview?.cost_saved_usd ?? 0) > 0;
  const hasCacheL1 = (overview?.cache_hits_l1 ?? 0) > 0;
  const hasTokenReduction = (overview?.token_reduction_pct ?? 0) > 0;
  const isEmptyTraffic =
    chartData.length === 0 || (overview !== null && overview.total_requests === 0);
  const showChartSkeleton =
    (loading && chartData.length === 0) || (showWakingBanner && !overview);

  const handleRetryNow = () => {
    if (gatewayState === "offline" || isColdStartError) {
      onRetryGateway();
    } else {
      void load(true);
    }
  };

  return (
    <div className="flex flex-col">
      {/* Console Header */}
      <header className="mb-3 flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 px-4 pb-3 pt-3.5 dark:border-white/[0.08] sm:mb-5 sm:gap-4 sm:px-5 sm:pb-4 sm:pt-5 lg:px-7">
        <div>
          <h1 className="text-lg font-medium tracking-[-0.02em] text-zinc-900 dark:text-zinc-100">
            Overview
          </h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Spend, latency, and cache hit rate.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="flex rounded-full border border-hairline bg-surface p-0.5">
            {DAY_OPTIONS.map((opt) => {
              const active = days === opt;
              return (
                <button
                  key={opt}
                  type="button"
                  onClick={() => setDays(opt)}
                  className={`relative rounded-full px-2.5 py-1 font-mono text-[11px] font-medium transition-colors ${
                    active ? "text-action-ink" : "text-ink-muted hover:text-ink"
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="overview-days"
                      transition={{ type: "spring", stiffness: 520, damping: 40, mass: 0.7 }}
                      className="absolute inset-0 rounded-full bg-action"
                    />
                  )}
                  <span className="relative z-10">{opt}d</span>
                </button>
              );
            })}
          </div>
          <motion.button
            type="button"
            whileTap={{ scale: 0.97 }}
            onClick={() => void load(true)}
            className="btn-secondary"
            disabled={loading}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </motion.button>
          <button
            type="button"
            onClick={onOpenGuide}
            aria-label="Overview guide"
            title="Overview guide"
            className="inline-flex h-[30px] w-[30px] items-center justify-center rounded-md border border-hairline bg-canvas text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
          >
            <HelpCircle className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      {/* Collapsible 1-row Gateway Banner */}
      <AnimatePresence initial={false}>
        {bannerOpen && (
          <motion.div
            data-tour="overview-banner"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: "auto" }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
            className="overflow-hidden border-y border-hairline bg-subtle/60"
          >
            <div className="flex items-center justify-between gap-2 px-4 py-2 sm:flex-wrap sm:gap-3 sm:px-5 sm:py-2.5 lg:px-7">
              <p className="min-w-0 truncate text-xs leading-relaxed text-ink-muted sm:whitespace-normal">
                <strong className="font-semibold text-ink">OpenAI-compatible LLM proxy</strong>
                <span className="hidden sm:inline">
                  {" · "}
                  Cuts API spend via{" "}
                  <span className="font-mono text-[11px] text-ink">
                    PII Redaction → L1/L2 Semantic Cache → Token Compression → ONNX Fast/Frontier
                    Routing
                  </span>
                </span>
              </p>
              <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
                <motion.button
                  type="button"
                  whileTap={{ scale: 0.97 }}
                  onClick={onOpenPlayground}
                  className="btn-primary whitespace-nowrap py-1 text-[11px] sm:text-xs"
                >
                  <span className="sm:hidden">Playground</span>
                  <span className="hidden sm:inline">Open Playground</span>
                  <ArrowRight className="h-3 w-3" />
                </motion.button>
                <button
                  type="button"
                  onClick={onOpenGuide}
                  className="btn-secondary hidden py-1 text-xs sm:inline-flex"
                >
                  <HelpCircle className="h-3 w-3" />
                  How it works
                </button>
                <button
                  type="button"
                  onClick={dismissBanner}
                  aria-label="Dismiss banner"
                  className="rounded p-1 text-ink-faint transition-colors hover:bg-subtle hover:text-ink"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {showWakingBanner && (
        <div
          role="status"
          aria-live="polite"
          className="flex flex-wrap items-center justify-between gap-2 border-b border-amber-500/25 bg-amber-500/[0.08] px-5 py-2.5 font-mono text-xs text-amber-700 dark:text-amber-300 lg:px-7"
        >
          <span className="inline-flex items-center gap-2">
            <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
            <span>Waking up gateway (~50s)…</span>
          </span>
          <span className="text-[11px] text-amber-700/80 dark:text-amber-300/75">
            Free-tier backend spins down when idle; retrying automatically.
          </span>
        </div>
      )}

      {showOfflineBanner && offlineMessage && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 border-b border-rose-500/30 bg-rose-500/10 px-5 py-2.5 font-mono text-xs text-rose-600 dark:text-rose-400 lg:px-7"
        >
          <span>
            {gatewayState === "offline" ? "Gateway offline: " : "Telemetry fetch failed: "}
            {offlineMessage}
          </span>
          <button
            type="button"
            onClick={handleRetryNow}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-rose-500/40 bg-canvas px-2.5 py-1 font-mono text-[11px] font-medium text-rose-600 transition-colors hover:bg-rose-500/10 focus:outline-none focus-visible:ring-1 focus-visible:ring-rose-500 dark:text-rose-300"
          >
            <RefreshCw className="h-3 w-3" />
            Retry now
          </button>
        </div>
      )}

      {/* Continuous 4-column hairline KPI strip (2x2 on mobile) */}
      <motion.section
        aria-label="Key metrics"
        data-tour="overview-kpis"
        variants={staggerRow}
        initial="hidden"
        animate="visible"
        className={`grid grid-cols-2 border-b border-hairline bg-surface lg:grid-cols-4 ${
          bannerOpen ? "" : "border-t"
        }`}
      >
        <motion.div
          variants={staggerItem}
          className="border-r border-hairline px-3.5 py-3 sm:px-5 sm:py-4 lg:px-6"
        >
          <div className="flex items-center justify-between gap-1.5 text-[10.5px] text-ink-muted sm:text-[11px]">
            <span className="truncate">
              {status?.sandbox_mode ? (
                <>
                  Cost Reduction{" "}
                  <span className="sm:hidden">(Sim)</span>
                  <span className="hidden sm:inline">(Simulated)</span>
                </>
              ) : (
                "Cost Reduction"
              )}
            </span>
            <span className="shrink-0 font-mono text-[10px] text-ink-faint">{days}d</span>
          </div>
          {loading && !overview ? (
            <>
              <div className="mt-1.5 h-6 w-20 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:mt-2 sm:h-7 sm:w-24" />
              <div className="mt-2 flex items-center justify-between gap-2 sm:mt-2.5">
                <div className="h-3 w-16 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:h-3.5 sm:w-20" />
                <div className="hidden h-3.5 w-16 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:block" />
              </div>
            </>
          ) : (
            <>
              <div
                className={`metric-num mt-1 text-lg font-semibold sm:mt-1.5 sm:text-2xl ${
                  hasCostReduction ? "text-positive" : "text-ink"
                }`}
              >
                {overview ? formatPct(overview.cost_reduction_pct) : "—"}
              </div>
              <div className="mt-1 flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 font-mono text-[10px] tabular-nums text-ink-faint sm:mt-1.5 sm:text-[11px]">
                <span className={hasCostSaved ? "text-positive" : "text-ink-faint"}>
                  {overview ? `${formatUsd(overview.cost_saved_usd)} saved` : "—"}
                </span>
                <span>{overview ? `${formatUsd(overview.cost_actual_usd)} spend` : "—"}</span>
              </div>
            </>
          )}
        </motion.div>

        <motion.div
          variants={staggerItem}
          className="px-3.5 py-3 sm:px-5 sm:py-4 lg:border-r lg:border-hairline lg:px-6"
        >
          <div className="flex items-center justify-between gap-1.5 text-[10.5px] text-ink-muted sm:text-[11px]">
            <span className="truncate">Cache Hit Rate</span>
            <span className="shrink-0 font-mono text-[10px] text-ink-faint">L1+L2</span>
          </div>
          {loading && !overview ? (
            <>
              <div className="mt-1.5 h-6 w-16 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:mt-2 sm:h-7 sm:w-20" />
              <div className="mt-2 flex items-center justify-between gap-2 sm:mt-2.5">
                <div className="h-3 w-10 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:h-3.5 sm:w-12" />
                <div className="h-3 w-10 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:h-3.5 sm:w-12" />
              </div>
            </>
          ) : (
            <>
              <div className="metric-num mt-1 text-lg font-semibold text-ink sm:mt-1.5 sm:text-2xl">
                {overview ? formatPct(overview.cache_hit_rate * 100) : "—"}
              </div>
              <div className="mt-1 flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 font-mono text-[10px] tabular-nums text-ink-faint sm:mt-1.5 sm:text-[11px]">
                <span className={hasCacheL1 ? "text-positive" : "text-ink-faint"}>
                  L1 {overview ? formatNumber(overview.cache_hits_l1) : "—"}
                </span>
                <span>L2 {overview ? formatNumber(overview.cache_hits_l2) : "—"}</span>
              </div>
            </>
          )}
        </motion.div>

        <motion.div
          variants={staggerItem}
          className="border-r border-t border-hairline px-3.5 py-3 sm:px-5 sm:py-4 lg:border-t-0 lg:px-6"
        >
          <div className="flex items-center justify-between gap-1.5 text-[10.5px] text-ink-muted sm:text-[11px]">
            <span className="truncate">Tokens Saved</span>
            <span className="hidden shrink-0 font-mono text-[10px] text-ink-faint sm:inline">
              compress + cache
            </span>
          </div>
          {loading && !overview ? (
            <>
              <div className="mt-1.5 h-6 w-20 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:mt-2 sm:h-7 sm:w-24" />
              <div className="mt-2 flex items-center justify-between gap-2 sm:mt-2.5">
                <div className="h-3 w-16 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:h-3.5 sm:w-20" />
                <div className="hidden h-3.5 w-16 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:block" />
              </div>
            </>
          ) : (
            <>
              <div className="metric-num mt-1 text-lg font-semibold text-ink sm:mt-1.5 sm:text-2xl">
                {overview ? formatNumber(overview.tokens_saved) : "—"}
              </div>
              <div className="mt-1 flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 font-mono text-[10px] tabular-nums text-ink-faint sm:mt-1.5 sm:text-[11px]">
                <span className={hasTokenReduction ? "text-positive" : "text-ink-faint"}>
                  {overview ? `${formatPct(overview.token_reduction_pct)} reduced` : "—"}
                </span>
                <span>{overview ? `${formatNumber(overview.tokens_orig)} orig` : "—"}</span>
              </div>
            </>
          )}
        </motion.div>

        <motion.div
          variants={staggerItem}
          className="border-t border-hairline px-3.5 py-3 sm:px-5 sm:py-4 lg:border-t-0 lg:px-6"
        >
          <div className="flex items-center justify-between gap-1.5 text-[10.5px] text-ink-muted sm:text-[11px]">
            <span className="truncate">Gateway Overhead</span>
            <span className="shrink-0 font-mono text-[10px] text-ink-faint">avg</span>
          </div>
          {loading && !overview ? (
            <>
              <div className="mt-1.5 h-6 w-16 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:mt-2 sm:h-7 sm:w-20" />
              <div className="mt-2 flex items-center justify-between gap-2 sm:mt-2.5">
                <div className="h-3 w-12 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:h-3.5 sm:w-16" />
                <div className="h-3 w-12 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05] sm:h-3.5 sm:w-16" />
              </div>
            </>
          ) : (
            <>
              <div className="metric-num mt-1 text-lg font-semibold text-ink sm:mt-1.5 sm:text-2xl">
                {overview ? formatMs(overview.avg_overhead_ms) : "—"}
              </div>
              <div className="mt-1 flex flex-wrap items-center justify-between gap-x-2 gap-y-0.5 font-mono text-[10px] tabular-nums text-ink-faint sm:mt-1.5 sm:text-[11px]">
                <span>P95 {overview ? formatMs(overview.p95_overhead_ms) : "—"}</span>
                <span>TTFT {overview ? formatMs(overview.avg_ttft_ms) : "—"}</span>
              </div>
            </>
          )}
        </motion.div>
      </motion.section>

      {/* Flat Recharts Row with stagger entrance */}
      <motion.section
        data-tour="overview-charts"
        variants={staggerRow}
        initial="hidden"
        animate="visible"
        className="grid grid-cols-1 divide-y divide-hairline border-b border-hairline lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] lg:divide-x lg:divide-y-0"
      >
        <motion.div variants={staggerItem} className="min-w-0 px-4 py-4 sm:px-5 sm:py-5 lg:px-7">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-[13px] font-semibold text-ink">Traffic &amp; Cache Hits</h2>
              <p className="font-mono text-[11px] text-ink-faint">
                {overview ? `${formatNumber(overview.total_requests)} total requests` : "—"} ·{" "}
                {timeseries?.days ?? days}d window
              </p>
            </div>
            <div className="flex items-center gap-3 font-mono text-[11px] text-ink-muted">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-0.5 w-3 bg-ink" />
                Requests
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-[2px] bg-emerald-500/80" />
                Cache hits
              </span>
            </div>
          </div>

          <div className="h-60 w-full">
            {showChartSkeleton ? (
              <div
                aria-hidden="true"
                className="flex h-full flex-col justify-end gap-3 border border-hairline/60 bg-surface/40 p-4"
              >
                <div className="flex h-full items-end gap-2">
                  {[32, 54, 41, 68, 49, 76, 62, 84, 58, 72, 46, 65].map((h, i) => (
                    <div
                      key={i}
                      style={{ height: `${h}%` }}
                      className="flex-1 animate-pulse rounded-t-sm bg-zinc-200/70 dark:bg-white/[0.05]"
                    />
                  ))}
                </div>
                <div className="flex justify-between gap-2">
                  {[0, 1, 2, 3, 4].map((i) => (
                    <div
                      key={i}
                      className="h-2.5 w-10 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]"
                    />
                  ))}
                </div>
              </div>
            ) : isEmptyTraffic ? (
              <div className="flex h-full flex-col items-center justify-center gap-3 border border-dashed border-hairline px-4 text-center">
                <p className="font-mono text-xs text-ink-faint">
                  No traffic recorded in this window.
                </p>
                <motion.button
                  type="button"
                  whileTap={{ scale: 0.97 }}
                  onClick={onOpenPlayground}
                  className="btn-primary text-xs"
                >
                  Send a test prompt in Playground →
                </motion.button>
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={chartData} margin={{ top: 6, right: 6, left: -20, bottom: 0 }}>
                  <CartesianGrid stroke={palette.grid} vertical={false} />
                  <XAxis
                    dataKey="label"
                    tick={{ fill: palette.axis, fontSize: 11, fontFamily: "JetBrains Mono" }}
                    axisLine={{ stroke: palette.grid }}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fill: palette.axis, fontSize: 11, fontFamily: "JetBrains Mono" }}
                    axisLine={false}
                    tickLine={false}
                    allowDecimals={false}
                  />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: palette.tooltipBg,
                      borderColor: palette.tooltipBorder,
                      borderRadius: "6px",
                      fontFamily: "JetBrains Mono",
                      fontSize: "11px",
                      color: palette.tooltipText,
                    }}
                    labelStyle={{ color: palette.tooltipText, marginBottom: 4 }}
                  />
                  <Bar
                    dataKey="cache_hits"
                    name="Cache Hits"
                    fill={palette.barCache}
                    radius={[2, 2, 0, 0]}
                    barSize={12}
                  />
                  <Line
                    type="monotone"
                    dataKey="requests"
                    name="Requests"
                    stroke={palette.linePrimary}
                    strokeWidth={1.75}
                    dot={false}
                    activeDot={{ r: 3, fill: palette.linePrimary, strokeWidth: 0 }}
                  />
                </ComposedChart>
              </ResponsiveContainer>
            )}
          </div>
        </motion.div>

        <motion.div variants={staggerItem} className="min-w-0 px-4 py-4 sm:px-5 sm:py-5 lg:px-7">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-[13px] font-semibold text-ink">Daily Cost Saved</h2>
              <p className="font-mono text-[11px] text-ink-faint">USD vs baseline</p>
            </div>
            <span
              className={`font-mono text-[11px] font-medium ${
                maxSavedUsd > 0 ? "text-positive" : "text-ink-faint"
              }`}
            >
              {formatUsd(maxSavedUsd)} peak
            </span>
          </div>

          <div className="h-60 w-full">
            {showChartSkeleton ? (
              <div
                aria-hidden="true"
                className="flex h-full flex-col justify-between border border-hairline/60 bg-surface/40 p-4"
              >
                <div className="flex flex-1 flex-col justify-around gap-3">
                  <div className="h-px w-full bg-hairline" />
                  <div className="h-10 w-full animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  <div className="h-px w-full bg-hairline" />
                  <div className="h-6 w-4/5 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  <div className="h-px w-full bg-hairline" />
                </div>
                <div className="mt-3 flex justify-between gap-2">
                  {[0, 1, 2, 3].map((i) => (
                    <div
                      key={i}
                      className="h-2.5 w-9 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]"
                    />
                  ))}
                </div>
              </div>
            ) : isEmptyTraffic ? (
              <div className="flex h-full flex-col items-center justify-center gap-3 border border-dashed border-hairline px-4 text-center">
                <p className="font-mono text-xs text-ink-faint">No savings recorded yet.</p>
                <motion.button
                  type="button"
                  whileTap={{ scale: 0.97 }}
                  onClick={onOpenPlayground}
                  className="btn-primary text-xs"
                >
                  Send a test prompt in Playground →
                </motion.button>
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ top: 6, right: 8, left: 4, bottom: 0 }}>
                  <CartesianGrid stroke={palette.grid} vertical={false} />
                  <XAxis
                    dataKey="label"
                    tick={{ fill: palette.axis, fontSize: 11, fontFamily: "JetBrains Mono" }}
                    axisLine={{ stroke: palette.grid }}
                    tickLine={false}
                  />
                  <YAxis
                    width={68}
                    tick={{ fill: palette.axis, fontSize: 10, fontFamily: "JetBrains Mono" }}
                    axisLine={false}
                    tickLine={false}
                    tickFormatter={(v: number) => formatUsdAxis(v, maxSavedUsd)}
                  />
                  <Tooltip
                    formatter={(val: number) => formatUsd(val, 4)}
                    contentStyle={{
                      backgroundColor: palette.tooltipBg,
                      borderColor: palette.tooltipBorder,
                      borderRadius: "6px",
                      fontFamily: "JetBrains Mono",
                      fontSize: "11px",
                      color: palette.tooltipText,
                    }}
                    labelStyle={{ color: palette.tooltipText, marginBottom: 4 }}
                  />
                  <Line
                    type="monotone"
                    dataKey="cost_saved_usd"
                    name="Saved"
                    stroke={palette.positive}
                    strokeWidth={1.75}
                    dot={false}
                    activeDot={{ r: 3, fill: palette.positive, strokeWidth: 0 }}
                  />
                </LineChart>
              </ResponsiveContainer>
            )}
          </div>
        </motion.div>
      </motion.section>

      {/* Bottom Split: Routing Breakdown + ONNX Router Operational Specs */}
      <section className="grid grid-cols-1 divide-y divide-hairline lg:grid-cols-2 lg:divide-x lg:divide-y-0">
        <div className="px-5 py-5 lg:px-7">
          <div className="mb-4 flex items-center justify-between gap-2">
            <h2 className="text-[13px] font-semibold text-ink">Routing Breakdown</h2>
            <span className="font-mono text-[11px] text-amber-600 dark:text-amber-400">
              {overview ? formatNumber(overview.total_redactions) : "0"} PII redacted
            </span>
          </div>

          <div className="flex h-2.5 w-full overflow-hidden rounded-sm bg-subtle">
            {routingTotal > 0 ? (
              routingSegments.map((seg, idx) =>
                seg.count > 0 ? (
                  <motion.div
                    key={seg.key}
                    initial={{ scaleX: 0 }}
                    animate={{ scaleX: 1 }}
                    transition={{
                      duration: 0.26,
                      delay: idx * 0.04,
                      ease: [0.22, 1, 0.36, 1],
                    }}
                    className={seg.color}
                    style={{
                      width: `${(seg.count / routingTotal) * 100}%`,
                      transformOrigin: "left",
                    }}
                    title={`${seg.label}: ${seg.count}`}
                  />
                ) : null
              )
            ) : (
              <div className="h-full w-full bg-hairline" />
            )}
          </div>

          <dl className="mt-5 grid grid-cols-2 divide-x divide-y divide-hairline border-y border-hairline sm:grid-cols-4 sm:divide-y-0">
            {routingSegments.map((seg) => {
              const pct = routingTotal > 0 ? (seg.count / routingTotal) * 100 : 0;
              return (
                <div key={seg.key} className="px-3 py-3 first:pl-0 last:pr-0">
                  <dt className="flex items-center gap-1.5 text-[11px] text-ink-muted">
                    <span className={`h-2 w-2 rounded-[2px] ${seg.color}`} />
                    {seg.label}
                  </dt>
                  <dd className="metric-num mt-1 text-lg font-semibold text-ink">
                    {formatNumber(seg.count)}
                  </dd>
                  <div className="metric-num text-[11px] text-ink-faint">{formatPct(pct)}</div>
                </div>
              );
            })}
          </dl>
        </div>

        <div data-tour="overview-router" className="px-5 py-5 lg:px-7">
          <div className="mb-4 flex items-center justify-between gap-2">
            <h2 className="text-[13px] font-semibold text-ink">ONNX Complexity Router</h2>
            <Badge variant={status?.router_ready ? "emerald" : "amber"}>
              {status?.router_ready ? "LOADED" : "FALLBACK"}
            </Badge>
          </div>

          {meta ? (
            <div className="space-y-4">
              <dl className="grid grid-cols-3 divide-x divide-hairline border-y border-hairline">
                <div className="py-3 pr-3">
                  <dt className="font-mono text-[10px] uppercase text-ink-faint">Features</dt>
                  <dd className="metric-num mt-1 text-sm font-semibold text-ink">
                    {meta.total_feature_dim ?? "—"}
                  </dd>
                  {meta.embedding_dim && (
                    <div className="font-mono text-[10px] text-ink-faint">
                      {meta.embedding_dim} emb + {meta.structural_features?.length ?? 0} struct
                    </div>
                  )}
                </div>
                <div className="px-3 py-3">
                  <dt className="font-mono text-[10px] uppercase text-ink-faint">Artifact</dt>
                  <dd className="metric-num mt-1 text-sm font-semibold text-ink">
                    {formatBytes(meta.onnx_size_bytes)}
                  </dd>
                  <div className="font-mono text-[10px] text-ink-faint">ONNX CPU</div>
                </div>
                <div className="py-3 pl-3">
                  <dt className="font-mono text-[10px] uppercase text-ink-faint">Schema</dt>
                  <dd className="metric-num mt-1 text-sm font-semibold text-ink">
                    {meta.feature_version ?? "v1"}
                  </dd>
                  <div className="truncate font-mono text-[10px] text-ink-faint">
                    {meta.embedding_model ? meta.embedding_model.split("/").pop() : "bge-small"}
                  </div>
                </div>
              </dl>

              {meta.profile_thresholds && (
                <div>
                  <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-ink-faint">
                    Frontier Score Cutoffs
                  </div>
                  <div className="grid grid-cols-2 divide-x divide-y divide-hairline border border-hairline bg-surface sm:grid-cols-4 sm:divide-y-0">
                    {Object.entries(meta.profile_thresholds).map(([profile, threshold]) => (
                      <div key={profile} className="px-2.5 py-2 text-center">
                        <div className="font-mono text-[10px] text-ink-faint">{profile}</div>
                        <div className="metric-num mt-0.5 text-xs font-semibold text-ink">
                          {Number(threshold).toFixed(2)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 font-mono text-[11px] text-ink-faint">
                <span>Runtime: onnxruntime (2 threads)</span>
                {typeof meta.escalation_margin === "number" && (
                  <span>Escalation band: -{meta.escalation_margin.toFixed(2)}</span>
                )}
              </div>
            </div>
          ) : (
            <div className="border border-dashed border-hairline bg-surface p-4 font-mono text-xs text-ink-muted">
              No <span className="text-ink">router_meta.json</span> reported. Run{" "}
              <span className="text-ink">python ml/train_router.py</span> in{" "}
              <span className="text-ink">backend/</span> to export the ONNX artifact.
            </div>
          )}
        </div>
      </section>
    </div>
  );
}
