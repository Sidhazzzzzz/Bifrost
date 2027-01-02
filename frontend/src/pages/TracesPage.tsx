import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Copy,
  HelpCircle,
  Loader2,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import {
  getRequestDetail,
  getRequests,
  isNetworkOrColdStartError,
  type GatewayState,
  type TraceRecord,
} from "../lib/api";
import { useWorkspace } from "../lib/workspace";
import {
  formatDateTime,
  formatMs,
  formatNumber,
  formatRelativeTime,
  formatUsd,
  shortTraceId,
} from "../lib/format";
import { useToast } from "../components/Toast";
import { Badge, CacheBadge } from "../components/Badge";
import { Select, type SelectOption } from "../components/ui/Select";

const PAGE_SIZE = 25;

const STAGE_ORDER = [
  { key: "guard_ms", label: "guard_ms", color: "bg-zinc-400" },
  { key: "redact_ms", label: "redact_ms", color: "bg-amber-500" },
  { key: "cache_ms", label: "cache_ms", color: "bg-emerald-500" },
  { key: "compress_ms", label: "compress_ms", color: "bg-zinc-500" },
  { key: "route_ms", label: "route_ms", color: "bg-zinc-700 dark:bg-zinc-300" },
  { key: "upstream_ms", label: "upstream_ms", color: "bg-zinc-900 dark:bg-zinc-100" },
];

const CACHE_PILLS: Array<{ value: string; label: string }> = [
  { value: "", label: "All" },
  { value: "L1_EXACT", label: "L1" },
  { value: "L2_SEMANTIC", label: "L2" },
  { value: "MISS", label: "Miss" },
];

const PROFILE_OPTIONS: SelectOption<string>[] = [
  { value: "", label: "Profile: All" },
  { value: "eco", label: "eco" },
  { value: "balanced", label: "balanced" },
  { value: "quality", label: "quality" },
  { value: "aggressive", label: "aggressive" },
];

interface TracesPageProps {
  gatewayState: GatewayState;
  statusError: string | null;
  gatewayOnlineTick: number;
  onGatewayUnreachable: () => void;
  onRetryGateway: () => void;
  onOpenGuide: () => void;
}

export function TracesPage({
  gatewayState,
  statusError,
  gatewayOnlineTick,
  onGatewayUnreachable,
  onRetryGateway,
  onOpenGuide,
}: TracesPageProps) {
  const { isPrivate } = useWorkspace();
  const { toast } = useToast();
  const [items, setItems] = useState<TraceRecord[]>([]);
  const [total, setTotal] = useState<number>(0);
  const [offset, setOffset] = useState<number>(0);

  const [query, setQuery] = useState<string>("");
  const [debouncedQuery, setDebouncedQuery] = useState<string>("");
  const [cacheFilter, setCacheFilter] = useState<string>("");
  const [profileFilter, setProfileFilter] = useState<string>("");
  const [escalatedOnly, setEscalatedOnly] = useState<boolean>(false);

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [isColdStartError, setIsColdStartError] = useState<boolean>(false);
  const [selected, setSelected] = useState<TraceRecord | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const detailAbortRef = useRef<AbortController | null>(null);
  const detailSeqRef = useRef<number>(0);
  const listAbortRef = useRef<AbortController | null>(null);
  const listSeqRef = useRef<number>(0);
  const lastOnlineTickRef = useRef<number>(gatewayOnlineTick);

  const closeDetail = useCallback(() => {
    detailSeqRef.current += 1;
    detailAbortRef.current?.abort();
    detailAbortRef.current = null;
    setDetailLoading(false);
    setSelected(null);
  }, []);

  useEffect(
    () => () => {
      detailSeqRef.current += 1;
      detailAbortRef.current?.abort();
      listSeqRef.current += 1;
      listAbortRef.current?.abort();
    },
    []
  );

  useEffect(() => {
    const trimmed = query.trim().slice(0, 120);
    if (trimmed === debouncedQuery) return;
    const timer = window.setTimeout(() => {
      setDebouncedQuery(trimmed);
      setOffset(0);
    }, 250);
    return () => window.clearTimeout(timer);
  }, [query, debouncedQuery]);

  const load = useCallback(
    async (notify = false) => {
      const seq = ++listSeqRef.current;
      listAbortRef.current?.abort();
      const controller = new AbortController();
      listAbortRef.current = controller;

      setLoading(true);
      setError(null);
      setIsColdStartError(false);
      try {
        const res = await getRequests(
          {
            limit: PAGE_SIZE,
            offset,
            cache_status: cacheFilter || undefined,
            profile: profileFilter || undefined,
            escalated: escalatedOnly ? true : undefined,
            q: debouncedQuery || undefined,
          },
          controller.signal
        );
        if (seq !== listSeqRef.current || controller.signal.aborted) return;
        setItems(res.items);
        setTotal(res.total);
        if (notify) toast("Traces refreshed", "success");
      } catch (err) {
        if (seq !== listSeqRef.current || controller.signal.aborted) return;
        const message = err instanceof Error ? err.message : "Failed to load traces";
        const coldStart = isNetworkOrColdStartError(err);
        setError(message);
        setIsColdStartError(coldStart);
        if (coldStart) {
          onGatewayUnreachable();
        } else if (notify) {
          toast(message, "error");
        }
      } finally {
        if (seq === listSeqRef.current) {
          listAbortRef.current = null;
          setLoading(false);
        }
      }
    },
    [
      offset,
      cacheFilter,
      profileFilter,
      escalatedOnly,
      debouncedQuery,
      onGatewayUnreachable,
      toast,
    ]
  );

  useEffect(() => {
    void load(false);
  }, [load]);

  useEffect(() => {
    if (gatewayOnlineTick > lastOnlineTickRef.current) {
      lastOnlineTickRef.current = gatewayOnlineTick;
      void load(false);
    }
  }, [gatewayOnlineTick, load]);

  useEffect(() => {
    if (!selected) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") closeDetail();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [selected, closeDetail]);

  const maxOverheadMs = useMemo(
    () => Math.max(1, ...items.map((r) => r.overhead_ms || 0)),
    [items]
  );

  const openDetail = async (trace: TraceRecord) => {
    const seq = ++detailSeqRef.current;
    detailAbortRef.current?.abort();
    const controller = new AbortController();
    detailAbortRef.current = controller;

    setSelected(trace);
    setDetailLoading(true);
    try {
      const fresh = await getRequestDetail(trace.trace_id, controller.signal);
      if (seq === detailSeqRef.current && !controller.signal.aborted) {
        setSelected(fresh);
      }
    } catch {
      // Keep row snapshot already shown (or ignore abort/stale errors).
    } finally {
      if (seq === detailSeqRef.current) {
        detailAbortRef.current = null;
        setDetailLoading(false);
      }
    }
  };

  const handleCopyTraceId = async (traceId: string) => {
    try {
      await navigator.clipboard.writeText(traceId);
      toast("Trace ID copied", "success");
    } catch {
      toast("Clipboard copy failed", "error");
    }
  };

  const pageStart = total === 0 ? 0 : offset + 1;
  const pageEnd = Math.min(total, offset + items.length);

  const stages = selected
    ? STAGE_ORDER.map((s) => ({
        ...s,
        ms: Number(selected.stage_timings?.[s.key] ?? 0),
      }))
    : [];
  const totalStageMs = stages.reduce((acc, s) => acc + s.ms, 0);
  let cumulativeMs = 0;

  return (
    <div className="flex flex-col">
      <header className="mb-5 flex flex-wrap items-center justify-between gap-4 border-b border-zinc-200 px-5 pb-4 pt-5 dark:border-white/[0.08] lg:px-7">
        <div>
          <h1 className="text-lg font-medium tracking-[-0.02em] text-zinc-900 dark:text-zinc-100">
            Traces
          </h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Routing, cache, and redaction logs.
          </p>
        </div>
        <div className="flex items-center gap-2">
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
            aria-label="Traces guide"
            title="Traces guide"
            className="inline-flex h-[30px] w-[30px] items-center justify-center rounded-md border border-hairline bg-canvas text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
          >
            <HelpCircle className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      {/* Single-Row Log Explorer Filter Toolbar */}
      <div
        data-tour="traces-filters"
        className="flex flex-wrap items-center gap-2.5 border-y border-hairline bg-surface px-5 py-2.5 lg:px-7"
      >
        {/* Search by Trace ID / Model */}
        <div className="relative min-w-[200px] flex-1 max-w-xs">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-faint" />
          <input
            type="text"
            value={query}
            maxLength={120}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search trace ID, model, or cache…"
            className="input-field w-full py-1 pl-8 pr-7 font-mono text-xs"
            aria-label="Search traces by ID, model, or cache status"
          />
          {query && (
            <button
              type="button"
              onClick={() => {
                setQuery("");
                setDebouncedQuery("");
                setOffset(0);
              }}
              className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-faint hover:text-ink"
              aria-label="Clear search"
            >
              <X className="h-3 w-3" />
            </button>
          )}
        </div>

        {/* Cache Status Segmented Pills */}
        <div
          className="flex rounded-md border border-hairline bg-canvas p-0.5"
          role="group"
          aria-label="Filter by cache status"
        >
          {CACHE_PILLS.map((pill) => {
            const active = cacheFilter === pill.value;
            return (
              <button
                key={pill.label}
                type="button"
                onClick={() => {
                  setOffset(0);
                  setCacheFilter(pill.value);
                }}
                className={`relative rounded px-2.5 py-1 font-mono text-[11px] font-medium transition-colors ${
                  active ? "text-action-ink" : "text-ink-muted hover:text-ink"
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="trace-cache-pill"
                    transition={{ type: "spring", stiffness: 520, damping: 38, mass: 0.7 }}
                    className="absolute inset-0 rounded bg-action"
                  />
                )}
                <span className="relative z-10">{pill.label}</span>
              </button>
            );
          })}
        </div>

        <Select
          compact
          value={profileFilter}
          onChange={(v) => {
            setOffset(0);
            setProfileFilter(v);
          }}
          options={PROFILE_OPTIONS}
          ariaLabel="Filter by profile"
          className="w-36"
          menuClassName="w-44"
        />

        {/* Escalated Toggle Pill */}
        <motion.button
          type="button"
          whileTap={{ scale: 0.97 }}
          aria-pressed={escalatedOnly}
          onClick={() => {
            setOffset(0);
            setEscalatedOnly((v) => !v);
          }}
          className={`inline-flex h-[28px] items-center gap-1.5 rounded-md border px-2.5 font-mono text-[11px] font-medium transition-colors ${
            escalatedOnly
              ? "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-400"
              : "border-hairline bg-canvas text-ink-muted hover:border-hairline-strong hover:text-ink"
          }`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              escalatedOnly ? "bg-amber-500" : "bg-ink-faint/50"
            }`}
          />
          Escalated
        </motion.button>

        <span className="ml-auto font-mono text-[11px] tabular-nums text-ink-faint">
          {debouncedQuery
            ? `${pageStart}–${pageEnd} of ${formatNumber(total)} matched`
            : `${pageStart}–${pageEnd} of ${formatNumber(total)}`}
        </span>
      </div>

      {gatewayState === "waking" || (isColdStartError && gatewayState === "checking") ? (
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
      ) : (
        (gatewayState === "offline" || (error && !isColdStartError)) && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-3 border-b border-rose-500/30 bg-rose-500/10 px-5 py-2.5 font-mono text-xs text-rose-600 dark:text-rose-400 lg:px-7"
          >
            <span>
              {gatewayState === "offline"
                ? `Gateway offline: ${statusError || "Gateway did not respond after 90s."}`
                : error}
            </span>
            <button
              type="button"
              onClick={() => {
                if (gatewayState === "offline" || isColdStartError) onRetryGateway();
                else void load(true);
              }}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-rose-500/40 bg-canvas px-2.5 py-1 font-mono text-[11px] font-medium text-rose-600 transition-colors hover:bg-rose-500/10 dark:text-rose-300"
            >
              <RefreshCw className="h-3 w-3" />
              Retry now
            </button>
          </div>
        )
      )}

      {/* High-Density Scannable Log Table */}
      <div data-tour="traces-table" className="overflow-x-auto border-b border-hairline">
        <table className="w-full min-w-[840px] text-left">
          <thead>
            <tr className="border-b border-zinc-200 bg-zinc-50/60 dark:border-white/[0.08] dark:bg-white/[0.02]">
              <th className="px-3.5 py-2.5 pl-5 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500 lg:pl-7">
                Time
              </th>
              <th className="px-3.5 py-2.5 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500">
                Trace
              </th>
              <th className="px-3.5 py-2.5 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500">
                Model Transition
              </th>
              <th className="px-3.5 py-2.5 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500">
                Cache
              </th>
              <th className="px-3.5 py-2.5 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500">
                Tokens
              </th>
              <th className="px-3.5 py-2.5 text-right text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500">
                Cost Saved
              </th>
              <th className="px-3.5 py-2.5 text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500">
                Overhead
              </th>
              <th className="px-3.5 py-2.5 pr-5 text-right text-[11px] font-medium uppercase tracking-[0.06em] text-zinc-500 lg:pr-7">
                Flags
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-200/70 dark:divide-white/[0.05]">
            {loading && items.length === 0 ? (
              Array.from({ length: 6 }).map((_, i) => (
                <tr key={`skeleton-${i}`}>
                  <td className="px-3.5 py-3 pl-5 lg:pl-7">
                    <div className="h-4 w-14 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  </td>
                  <td className="px-3.5 py-3">
                    <div className="h-4 w-16 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  </td>
                  <td className="px-3.5 py-3">
                    <div className="h-4 w-40 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  </td>
                  <td className="px-3.5 py-3">
                    <div className="h-5 w-20 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  </td>
                  <td className="px-3.5 py-3">
                    <div className="h-4 w-24 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  </td>
                  <td className="px-3.5 py-3">
                    <div className="ml-auto h-4 w-16 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  </td>
                  <td className="px-3.5 py-3">
                    <div className="h-4 w-28 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  </td>
                  <td className="px-3.5 py-3 pr-5 lg:pr-7">
                    <div className="ml-auto h-5 w-10 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
                  </td>
                </tr>
              ))
            ) : items.length === 0 ? (
              <tr>
                <td
                  colSpan={8}
                  className="px-5 py-12 text-center text-[13px] text-ink-faint"
                >
                  No traces match the active filters.
                </td>
              </tr>
            ) : (
              items.map((row) => {
                const changed = row.model_served !== row.model_requested;
                const savedPct =
                  row.tokens_in_orig > 0
                    ? Math.round((row.tokens_saved / row.tokens_in_orig) * 100)
                    : 0;
                const latencyPct = Math.max(
                  4,
                  Math.min(100, (row.overhead_ms / maxOverheadMs) * 100)
                );

                return (
                  <tr
                    key={row.trace_id}
                    onClick={() => void openDetail(row)}
                    className={`cursor-pointer transition-colors duration-100 hover:bg-zinc-50 dark:hover:bg-white/[0.02] ${
                      selected?.trace_id === row.trace_id
                        ? "bg-zinc-50 dark:bg-white/[0.03]"
                        : ""
                    }`}
                  >
                    <td
                      className="whitespace-nowrap px-3.5 py-3 pl-5 font-mono text-[12px] tabular-nums text-ink-muted lg:pl-7"
                      title={formatDateTime(row.created_at)}
                    >
                      {formatRelativeTime(row.created_at)}
                    </td>
                    <td className="px-3.5 py-3 font-mono text-[12px] tabular-nums text-ink-faint">
                      {shortTraceId(row.trace_id)}
                    </td>
                    <td className="whitespace-nowrap px-3.5 py-3 font-mono text-[13px] text-ink">
                      {changed ? (
                        <span className="inline-flex items-center gap-1.5">
                          <span className="text-ink-faint">{row.model_requested}</span>
                          <ArrowRight className="h-3 w-3 text-ink-faint" />
                          <span className="font-medium text-ink">{row.model_served}</span>
                        </span>
                      ) : (
                        <span className="font-medium text-ink">{row.model_served}</span>
                      )}
                    </td>
                    <td className="px-3.5 py-3 text-[13px]">
                      <CacheBadge status={row.cache_status} />
                    </td>
                    <td className="whitespace-nowrap px-3.5 py-3 font-mono text-[12px] tabular-nums">
                      <span className="inline-flex items-center gap-1 text-ink-muted tabular-nums">
                        <span>{formatNumber(row.tokens_in_orig)}</span>
                        <ArrowRight className="h-2.5 w-2.5 text-ink-faint" />
                        <span className="text-ink">{formatNumber(row.tokens_in_sent)}</span>
                      </span>
                      {savedPct > 0 && (
                        <span className="ml-1.5 inline-flex items-center rounded-md bg-emerald-500/10 px-1.5 py-0.5 text-[11px] font-medium leading-none tracking-tight text-emerald-600 ring-1 ring-inset ring-emerald-500/20 dark:text-emerald-400">
                          -{savedPct}%
                        </span>
                      )}
                    </td>
                    <td
                      className={`metric-num px-3.5 py-3 text-right text-[13px] tabular-nums ${
                        row.cost_saved_usd > 0 ? "text-positive font-medium" : "text-ink-faint"
                      }`}
                    >
                      {row.cost_saved_usd > 0 ? formatUsd(row.cost_saved_usd) : "$0.0000"}
                    </td>
                    <td className="px-3.5 py-3 text-[13px]">
                      <div className="flex items-center gap-2">
                        <div className="h-1.5 w-16 overflow-hidden rounded-full bg-subtle">
                          <div
                            className={`h-full rounded-full ${
                              row.cache_status === "L1_EXACT" ||
                              row.cache_status === "L2_SEMANTIC"
                                ? "bg-emerald-500"
                                : "bg-zinc-500 dark:bg-zinc-400"
                            }`}
                            style={{ width: `${latencyPct}%` }}
                          />
                        </div>
                        <span className="metric-num w-14 text-right text-[12px] tabular-nums text-ink-muted">
                          {formatMs(row.overhead_ms)}
                        </span>
                      </div>
                    </td>
                    <td className="px-3.5 py-3 pr-5 text-right text-[13px] lg:pr-7">
                      <div className="inline-flex items-center gap-1">
                        {row.escalated && <Badge variant="amber">ESC</Badge>}
                        {row.redaction_count > 0 && (
                          <Badge variant="amber">PII:{row.redaction_count}</Badge>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination Bar */}
      <div className="flex items-center justify-between bg-surface px-5 py-2.5 lg:px-7">
        <button
          type="button"
          className="btn-secondary"
          disabled={offset === 0 || loading}
          onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          Prev
        </button>
        <span className="font-mono text-[11px] tabular-nums text-ink-faint">
          Page {Math.floor(offset / PAGE_SIZE) + 1} / {Math.max(1, Math.ceil(total / PAGE_SIZE))}
        </span>
        <button
          type="button"
          className="btn-secondary"
          disabled={offset + PAGE_SIZE >= total || loading}
          onClick={() => setOffset((o) => o + PAGE_SIZE)}
        >
          Next
          <ChevronRight className="h-3.5 w-3.5" />
        </button>
      </div>

      {/* Spring Slide-Over Trace Detail Drawer */}
      <AnimatePresence>
        {selected && (
          <div className="fixed inset-0 z-50 flex justify-end">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.14 }}
              onClick={closeDetail}
              className="absolute inset-0 bg-black/50 backdrop-blur-[2px]"
            />
            <motion.aside
              initial={{ x: "100%" }}
              animate={{ x: 0 }}
              exit={{ x: "100%" }}
              transition={{ type: "spring", stiffness: 460, damping: 42 }}
              className="relative flex h-full w-full max-w-2xl flex-col border-l border-hairline bg-surface"
            >
              {/* Drawer Header */}
              <div className="flex items-start justify-between gap-3 border-b border-hairline px-5 py-4">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono text-sm font-semibold text-ink">
                      {selected.model_served}
                    </span>
                    <CacheBadge status={selected.cache_status} />
                    {selected.escalated && <Badge variant="amber">ESCALATED</Badge>}
                    {selected.redaction_count > 0 && (
                      <Badge variant="amber">PII:{selected.redaction_count}</Badge>
                    )}
                  </div>
                  <div className="mt-1 flex items-center gap-1.5">
                    <span className="truncate font-mono text-[11px] text-ink-faint">
                      {selected.trace_id}
                    </span>
                    <button
                      type="button"
                      onClick={() => void handleCopyTraceId(selected.trace_id)}
                      className="inline-flex shrink-0 items-center gap-1 rounded px-1 py-0.5 font-mono text-[10px] text-ink-faint transition-colors hover:bg-subtle hover:text-ink"
                      aria-label="Copy trace ID"
                    >
                      <Copy className="h-3 w-3" />
                      Copy
                    </button>
                  </div>
                  {/* Latency Pills */}
                  <div className="mt-2.5 flex flex-wrap items-center gap-1.5 font-mono text-[10px] tabular-nums">
                    <span className="rounded border border-hairline bg-canvas px-2 py-0.5 text-ink-muted">
                      total <strong className="text-ink">{formatMs(selected.total_ms)}</strong>
                    </span>
                    <span className="rounded border border-hairline bg-canvas px-2 py-0.5 text-ink-muted">
                      ttft <strong className="text-ink">{formatMs(selected.ttft_ms)}</strong>
                    </span>
                    <span className="rounded border border-hairline bg-canvas px-2 py-0.5 text-ink-muted">
                      overhead{" "}
                      <strong className="text-ink">{formatMs(selected.overhead_ms)}</strong>
                    </span>
                    <span className="rounded border border-emerald-600/25 bg-emerald-600/10 px-2 py-0.5 text-positive dark:border-emerald-500/25 dark:bg-emerald-500/10">
                      saved {formatUsd(selected.cost_saved_usd)}
                    </span>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={closeDetail}
                  className="rounded p-1 text-ink-faint transition-colors hover:bg-subtle hover:text-ink"
                  aria-label="Close trace detail"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="flex-1 divide-y divide-hairline overflow-y-auto">
                {detailLoading && (
                  <div className="px-5 py-2 font-mono text-[11px] text-ink-faint">
                    Syncing trace…
                  </div>
                )}

                {/* Proportional Stage Waterfall (Gantt-style) */}
                <div className="animate-row-in space-y-3 px-5 py-4">
                  <div className="flex items-center justify-between">
                    <h3 className="font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-faint">
                      Stage Waterfall
                    </h3>
                    <span className="metric-num text-[11px] text-ink-faint">
                      {formatMs(totalStageMs)} total stages
                    </span>
                  </div>

                  <div className="space-y-2.5" key={selected.trace_id}>
                    {stages.map((stage, idx) => {
                      const pct = totalStageMs > 0 ? (stage.ms / totalStageMs) * 100 : 0;
                      const leftPct = totalStageMs > 0 ? (cumulativeMs / totalStageMs) * 100 : 0;
                      const widthPct =
                        totalStageMs > 0 ? Math.max(stage.ms > 0 ? 1.5 : 0, pct) : 0;
                      cumulativeMs += stage.ms;

                      return (
                        <div
                          key={stage.key}
                          className="grid grid-cols-[76px_1fr_78px] items-center gap-2.5 sm:grid-cols-[96px_1fr_98px]"
                        >
                          <span className="font-mono text-[11px] text-ink-muted">{stage.label}</span>
                          <div className="relative h-3 rounded-sm bg-subtle">
                            <motion.div
                              initial={{ scaleX: 0 }}
                              animate={{ scaleX: 1 }}
                              transition={{
                                duration: 0.24,
                                delay: 0.04 + idx * 0.03,
                                ease: [0.22, 1, 0.36, 1],
                              }}
                              className={`absolute top-0 h-3 rounded-sm ${stage.color}`}
                              style={{
                                left: `${Math.min(leftPct, 98.5)}%`,
                                width: `${Math.min(widthPct, 100 - Math.min(leftPct, 98.5))}%`,
                                transformOrigin: "left",
                              }}
                            />
                          </div>
                          <span className="metric-num text-right text-[11px] text-ink">
                            {stage.ms.toFixed(2)}ms{" "}
                            <span className="text-ink-faint">({pct.toFixed(0)}%)</span>
                          </span>
                        </div>
                      );
                    })}
                  </div>
                </div>

                {/* Request Metadata Strip */}
                <dl className="grid grid-cols-2 divide-x divide-y divide-hairline font-mono text-[11px] sm:grid-cols-4 sm:divide-y-0">
                  <div className="px-4 py-3">
                    <dt className="text-[10px] uppercase text-ink-faint">Requested</dt>
                    <dd className="mt-0.5 truncate text-ink">{selected.model_requested}</dd>
                  </div>
                  <div className="px-4 py-3">
                    <dt className="text-[10px] uppercase text-ink-faint">Profile</dt>
                    <dd className="mt-0.5 text-ink">{selected.profile}</dd>
                  </div>
                  <div className="px-4 py-3">
                    <dt className="text-[10px] uppercase text-ink-faint">Tokens (I/S/O)</dt>
                    <dd className="mt-0.5 tabular-nums text-ink">
                      {selected.tokens_in_orig}/{selected.tokens_in_sent}/{selected.tokens_out}
                    </dd>
                  </div>
                  <div className="px-4 py-3">
                    <dt className="text-[10px] uppercase text-ink-faint">Similarity</dt>
                    <dd className="mt-0.5 tabular-nums text-positive">
                      {selected.similarity_score !== null
                        ? selected.similarity_score.toFixed(4)
                        : "—"}
                    </dd>
                  </div>
                </dl>

                {/* Redaction Tags */}
                {selected.diff_payload?.redaction_tags &&
                  selected.diff_payload.redaction_tags.length > 0 && (
                    <div className="space-y-2 px-5 py-4">
                      <h3 className="font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-faint">
                        Redacted Entities ({selected.redaction_count})
                      </h3>
                      <div className="flex flex-wrap gap-1.5">
                        {selected.diff_payload.redaction_tags.map((tag) => (
                          <Badge key={tag} variant="amber">
                            {tag}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}

                {/* Side-by-Side Prompt Compression Diff */}
                <div className="animate-row-in space-y-2.5 px-5 py-4">
                  <div className="flex items-center justify-between">
                    <h3 className="font-mono text-[10px] font-semibold uppercase tracking-wider text-ink-faint">
                      Prompt Compression Diff
                    </h3>
                    {typeof selected.diff_payload?.ratio === "number" && (
                      <Badge variant="emerald">
                        ratio {(selected.diff_payload.ratio * 100).toFixed(1)}%
                      </Badge>
                    )}
                  </div>

                  {selected.diff_payload?.original_preview ||
                  selected.diff_payload?.compressed_preview ? (
                    <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                      <div className="rounded-lg border border-hairline bg-canvas p-3">
                        <div className="mb-1.5 flex items-center justify-between font-mono text-[10px] uppercase text-ink-faint">
                          <span>Original</span>
                          <span>{selected.tokens_in_orig} tok</span>
                        </div>
                        <pre className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-ink-muted">
                          {selected.diff_payload.original_preview || "—"}
                        </pre>
                      </div>
                      <div className="rounded-lg border border-emerald-600/25 bg-emerald-600/5 p-3 dark:border-emerald-500/25 dark:bg-emerald-500/5">
                        <div className="mb-1.5 flex items-center justify-between font-mono text-[10px] uppercase text-positive">
                          <span>Compressed</span>
                          <span>{selected.tokens_in_sent} tok</span>
                        </div>
                        <pre className="whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-ink">
                          {selected.diff_payload.compressed_preview || "—"}
                        </pre>
                      </div>
                    </div>
                  ) : (
                    <p className="font-mono text-xs text-ink-faint">
                      {!isPrivate
                        ? "Prompt previews are hidden in public sandbox mode."
                        : "No compression preview recorded for this trace."}
                    </p>
                  )}
                </div>
              </div>
            </motion.aside>
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}
