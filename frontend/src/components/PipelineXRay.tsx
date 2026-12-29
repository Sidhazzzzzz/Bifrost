import { useState } from "react";
import { Check, ChevronDown, Copy } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { BifrostHeaders, BifrostProfile } from "../lib/api";
import { useToast } from "./Toast";

export const PROFILE_THRESHOLDS: Record<BifrostProfile, number> = {
  eco: 0.72,
  balanced: 0.5,
  quality: 0.25,
  aggressive: 0.8,
};

const FAST_MODEL_PREFIXES = [
  "gpt-4o-mini",
  "claude-haiku-5-5",
  "gemini-2.5-flash",
  "sandbox-fast",
];

function isFastModel(model: string): boolean {
  const lower = model.toLowerCase();
  return FAST_MODEL_PREFIXES.some(
    (prefix) => lower === prefix || lower.startsWith(`${prefix}-`) || lower.startsWith(`${prefix}@`)
  );
}

type StageTone = "armed" | "active" | "emerald" | "amber" | "neutral" | "rose";

interface PipelineStage {
  index: number;
  name: string;
  subtitle: string;
  badge: string;
  tone: StageTone;
  timing?: string;
}

const DOT_STYLES: Record<StageTone, string> = {
  armed: "border-hairline-strong bg-surface",
  active: "border-emerald-500 bg-emerald-500 animate-pulse",
  emerald: "border-emerald-500 bg-emerald-500",
  amber: "border-amber-500 bg-amber-500",
  neutral: "border-ink-muted bg-ink-muted",
  rose: "border-rose-500 bg-rose-500",
};

const BADGE_STYLES: Record<StageTone, string> = {
  armed: "border-hairline bg-canvas text-ink-muted",
  active:
    "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 dark:border-emerald-500/25 dark:bg-emerald-500/10 dark:text-emerald-400",
  emerald:
    "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 dark:border-emerald-500/25 dark:bg-emerald-500/10 dark:text-emerald-400",
  amber:
    "border-amber-600/25 bg-amber-600/10 text-amber-700 dark:border-amber-500/25 dark:bg-amber-500/10 dark:text-amber-400",
  neutral: "border-hairline bg-subtle text-ink-muted",
  rose:
    "border-rose-600/25 bg-rose-600/10 text-rose-700 dark:border-rose-500/25 dark:bg-rose-500/10 dark:text-rose-400",
};

export interface PipelineXRayProps {
  headers: BifrostHeaders | null;
  modelRequested: string;
  profile: BifrostProfile;
  stream: boolean;
  cacheBypass: boolean;
  routePin: boolean;
  byokActive: boolean;
  streaming: boolean;
  turnNumber: number | null;
  error: string | null;
  errorStatus?: number | null;
  stopped: boolean;
  elapsedMs: number | null;
}

function buildRawHeaderEntries(headers: BifrostHeaders | null): Array<[string, string | null]> {
  return [
    ["X-Bifrost-Trace-Id", headers?.traceId ?? null],
    ["X-Bifrost-Mode", headers?.mode ?? null],
    ["X-Bifrost-Cache", headers?.cache ?? null],
    ["X-Bifrost-Similarity", headers?.similarity ?? null],
    ["X-Bifrost-Model-Served", headers?.modelServed ?? null],
    ["X-Bifrost-Complexity-Score", headers?.complexityScore ?? null],
    ["X-Bifrost-Escalated", headers?.escalated ?? null],
    ["X-Bifrost-Tokens-Saved", headers?.tokensSaved ?? null],
    ["X-Bifrost-Cost-Saved-Usd", headers?.costSavedUsd ?? null],
    ["X-Bifrost-Overhead-Ms", headers?.overheadMs ?? null],
    ["X-Bifrost-Redactions", headers?.redactions ?? null],
  ];
}

export function PipelineXRay({
  headers,
  modelRequested,
  profile,
  stream,
  cacheBypass,
  routePin,
  byokActive,
  streaming,
  turnNumber,
  error,
  errorStatus = null,
  stopped,
  elapsedMs,
}: PipelineXRayProps) {
  const { toast } = useToast();
  const [headersOpen, setHeadersOpen] = useState(false);
  const [copiedJson, setCopiedJson] = useState(false);

  const threshold = PROFILE_THRESHOLDS[profile];
  const hasResponse = Boolean(headers?.traceId);
  const blockedBeforePipeline =
    Boolean(error) &&
    !hasResponse &&
    (errorStatus === 401 || errorStatus === 413 || errorStatus === 429);
  const unknownFailure = Boolean(error) && !hasResponse && !blockedBeforePipeline;
  const isCacheHit = hasResponse && (headers?.cache === "L1_EXACT" || headers?.cache === "L2_SEMANTIC");
  const tokensSaved = hasResponse && headers?.tokensSaved ? Number(headers.tokensSaved) : 0;
  const costSaved = hasResponse && headers?.costSavedUsd ? Number(headers.costSavedUsd) : 0;
  const redactions = hasResponse && headers?.redactions ? Number(headers.redactions) : 0;
  const complexityNum =
    hasResponse &&
    headers?.complexityScore !== null &&
    headers?.complexityScore !== undefined &&
    headers.complexityScore !== ""
      ? Math.max(0, Math.min(1, Number(headers.complexityScore)))
      : null;
  const similarityPct =
    hasResponse &&
    headers?.similarity !== null &&
    headers?.similarity !== undefined &&
    headers.similarity !== ""
      ? (Number(headers.similarity) * 100).toFixed(1)
      : null;
  const servedTier =
    hasResponse && headers?.modelServed
      ? isFastModel(headers.modelServed)
        ? "fast"
        : "frontier"
      : null;
  const escalated = hasResponse && headers?.escalated === "true";

  const stages: PipelineStage[] = [
    {
      index: 1,
      name: "Guard & Auth",
      subtitle: blockedBeforePipeline
        ? "Rejected before pipeline"
        : unknownFailure
          ? "Telemetry unavailable"
          : hasResponse
            ? headers!.mode === "live"
              ? "BYOK key · SSRF check"
              : "Sandbox tenant · RPM"
            : byokActive
              ? "BYOK · SSRF guard"
              : "SHA-256 · RPM cap",
      badge: blockedBeforePipeline
        ? "Blocked"
        : unknownFailure
          ? "Unknown"
          : hasResponse
            ? "Passed"
            : streaming
              ? "Checking"
              : "Armed",
      tone: blockedBeforePipeline
        ? "rose"
        : unknownFailure
          ? "neutral"
          : hasResponse
            ? "emerald"
            : streaming
              ? "active"
              : "armed",
    },
    {
      index: 2,
      name: "PII Redactor",
      subtitle: blockedBeforePipeline
        ? "Not reached"
        : unknownFailure
          ? "Telemetry unavailable"
          : hasResponse
            ? redactions > 0
              ? "Secrets masked pre-dispatch"
              : "No secrets or PII detected"
            : "API keys, JWT, PII",
      badge: blockedBeforePipeline
        ? "Skipped"
        : unknownFailure
          ? "Unknown"
          : hasResponse
            ? redactions > 0
              ? `${redactions} masked`
              : "0 PII"
            : streaming
              ? "Scanning"
              : "Armed",
      tone: blockedBeforePipeline || unknownFailure
        ? "neutral"
        : hasResponse
          ? redactions > 0
            ? "amber"
            : "emerald"
          : streaming
            ? "active"
            : "armed",
    },
    {
      index: 3,
      name: "Semantic Cache",
      subtitle: blockedBeforePipeline
        ? "Not reached"
        : unknownFailure
          ? "Telemetry unavailable"
          : hasResponse
            ? headers!.cache === "L1_EXACT"
              ? "Exact SHA-256 Redis hit"
              : headers!.cache === "L2_SEMANTIC"
                ? "bge-small cosine match"
                : headers!.cache === "BYPASS"
                  ? "Skipped by request flag"
                  : "No match in L1 or L2"
            : cacheBypass
              ? "Skipped on next send"
              : "L1 Redis + L2 vector",
      badge: blockedBeforePipeline
        ? "Skipped"
        : unknownFailure
          ? "Unknown"
          : hasResponse
            ? headers!.cache === "L1_EXACT"
              ? "L1 100%"
              : headers!.cache === "L2_SEMANTIC"
                ? similarityPct
                  ? `L2 ${similarityPct}%`
                  : "L2 Hit"
                : headers!.cache === "BYPASS"
                  ? "Bypassed"
                  : "Miss"
            : cacheBypass
              ? "Bypassed"
              : streaming
                ? "Lookup"
                : "L1+L2 armed",
      tone: blockedBeforePipeline || unknownFailure
        ? "neutral"
        : hasResponse
          ? isCacheHit
            ? "emerald"
            : headers!.cache === "BYPASS"
              ? "amber"
              : "neutral"
          : cacheBypass
            ? "amber"
            : streaming
              ? "active"
              : "armed",
    },
    {
      index: 4,
      name: "ONNX Router",
      subtitle: blockedBeforePipeline
        ? "Not reached"
        : unknownFailure
          ? "Telemetry unavailable"
          : hasResponse
            ? escalated
              ? "Escalated to frontier tier"
              : isCacheHit
                ? "Reused cached route"
                : `${profile} · cutoff ${threshold.toFixed(2)}`
            : routePin
              ? `Pinned to ${modelRequested}`
              : `${profile} · cutoff ${threshold.toFixed(2)}`,
      badge: blockedBeforePipeline
        ? "Skipped"
        : unknownFailure
          ? "Unknown"
          : hasResponse
            ? headers!.modelServed ?? modelRequested
            : routePin
              ? "Pinned"
              : streaming
                ? "Scoring"
                : "Armed",
      tone: blockedBeforePipeline || unknownFailure
        ? "neutral"
        : hasResponse
          ? escalated
            ? "amber"
            : servedTier === "fast"
              ? "emerald"
              : "neutral"
          : routePin
            ? "amber"
            : streaming
              ? "active"
              : "armed",
    },
    {
      index: 5,
      name: "Token Compressor",
      subtitle: blockedBeforePipeline
        ? "Not reached"
        : unknownFailure
          ? "Telemetry unavailable"
          : hasResponse
            ? isCacheHit
              ? "Short-circuited on cache hit"
              : tokensSaved > 0
                ? `${profile} pass · code safe`
                : "No reducible filler found"
            : profile === "aggressive"
              ? "Aggressive filler pruning"
              : "Safe · preserves code",
      badge: blockedBeforePipeline
        ? "Skipped"
        : unknownFailure
          ? "Unknown"
          : hasResponse
            ? isCacheHit
              ? `${tokensSaved} saved`
              : tokensSaved > 0
                ? `-${tokensSaved} tok`
                : "0 saved"
            : streaming
              ? "Ready"
              : profile === "aggressive"
                ? "Aggressive"
                : "Safe",
      tone: blockedBeforePipeline || unknownFailure
        ? "neutral"
        : hasResponse
          ? tokensSaved > 0
            ? "emerald"
            : "neutral"
          : streaming
            ? "active"
            : "armed",
    },
    {
      index: 6,
      name: "Upstream / SSE",
      subtitle: blockedBeforePipeline
        ? "Not reached"
        : unknownFailure
          ? errorStatus
            ? `Request failed (HTTP ${errorStatus})`
            : "Request failed · no trace headers"
          : hasResponse
            ? isCacheHit
              ? stream
                ? "Replayed from cache (SSE)"
                : "Served from cache (JSON)"
              : headers!.mode === "live"
                ? "Proxied via BYOK provider"
                : "Deterministic sandbox mock"
            : `${stream ? "SSE stream" : "JSON"} · ${byokActive ? "Live BYOK" : "Sandbox"}`,
      badge: blockedBeforePipeline
        ? "Skipped"
        : error
          ? "Error"
          : stopped
            ? "Stopped"
            : streaming
              ? "Streaming"
              : hasResponse
                ? "Complete"
                : stream
                  ? "SSE ready"
                  : "JSON ready",
      tone: blockedBeforePipeline
        ? "neutral"
        : error
          ? "rose"
          : stopped
            ? "amber"
            : streaming
              ? "active"
              : hasResponse
                ? "emerald"
                : "armed",
      timing: hasResponse && headers?.overheadMs ? `${headers.overheadMs}ms overhead` : undefined,
    },
  ];

  const rawEntries = buildRawHeaderEntries(headers);

  const handleCopyJson = async () => {
    const payload = Object.fromEntries(rawEntries);
    try {
      await navigator.clipboard.writeText(JSON.stringify(payload, null, 2));
      setCopiedJson(true);
      toast("Headers copied as JSON", "success");
      window.setTimeout(() => setCopiedJson(false), 1600);
    } catch {
      toast("Clipboard copy failed", "error");
    }
  };

  return (
    <motion.div
      key={turnNumber ?? "armed"}
      initial={{ opacity: 0.72, y: 3 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
      className="divide-y divide-hairline"
    >
      {/* Context strip */}
      <div className="flex items-center justify-between bg-canvas/50 px-5 py-2 font-mono text-[10px] text-ink-faint">
        <span>
          {turnNumber !== null
            ? `Turn #${turnNumber} telemetry`
            : "Armed for next request"}
        </span>
        <span className="uppercase">{profile}</span>
      </div>

      {/* 6-Stage Vertical Pipeline Visualizer */}
      <section className="px-5 py-4">
        <div className="mb-3 flex items-center justify-between">
          <span className="font-mono text-[10px] uppercase tracking-wider text-ink-faint">
            Pipeline Stages
          </span>
          {headers?.overheadMs ? (
            <span className="metric-num font-mono text-[10px] text-ink-muted">
              {headers.overheadMs}ms gw
            </span>
          ) : elapsedMs !== null ? (
            <span className="metric-num font-mono text-[10px] text-ink-faint">
              {Math.round(elapsedMs)}ms total
            </span>
          ) : (
            <span className="font-mono text-[10px] text-emerald-600 dark:text-emerald-400">
              Ready
            </span>
          )}
        </div>

        <ol className="relative space-y-2.5">
          {/* Thin vertical track */}
          <span
            aria-hidden="true"
            className="absolute bottom-3 left-[7px] top-3 w-px bg-hairline-strong"
          />

          {stages.map((stage, idx) => (
            <motion.li
              key={stage.index}
              initial={{ opacity: 0.6, x: -2 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ duration: 0.16, delay: idx * 0.025 }}
              className="relative flex items-start gap-3"
            >
              <span
                className={`relative z-10 mt-1.5 h-[15px] w-[15px] shrink-0 rounded-full border-2 transition-colors ${DOT_STYLES[stage.tone]}`}
              />
              <div className="min-w-0 flex-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-[12px] font-medium text-ink">
                    <span className="mr-1 font-mono text-[10px] text-ink-faint">
                      {stage.index}.
                    </span>
                    {stage.name}
                  </span>
                  <span
                    className={`inline-flex shrink-0 items-center rounded border px-1.5 py-0.5 font-mono text-[9.5px] font-medium leading-none tabular-nums ${BADGE_STYLES[stage.tone]}`}
                  >
                    {stage.badge}
                  </span>
                </div>
                <div className="mt-0.5 flex items-center justify-between gap-2 font-mono text-[10px] text-ink-faint">
                  <span className="truncate">{stage.subtitle}</span>
                  {stage.timing && <span className="shrink-0 tabular-nums">{stage.timing}</span>}
                </div>
              </div>
            </motion.li>
          ))}
        </ol>
      </section>

      {/* Complexity Meter */}
      <section className="px-5 py-4">
        <div className="mb-2 flex items-center justify-between font-mono text-[10px]">
          <span className="uppercase tracking-wider text-ink-faint">Complexity Meter</span>
          <span className="tabular-nums text-ink">
            {complexityNum !== null
              ? complexityNum.toFixed(3)
              : `cutoff ${threshold.toFixed(2)}`}
          </span>
        </div>

        <div className="relative h-2 w-full rounded-full bg-subtle">
          {complexityNum !== null && (
            <>
              <motion.div
                initial={{ scaleX: 0 }}
                animate={{ scaleX: complexityNum }}
                transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
                style={{ transformOrigin: "left" }}
                className={`h-full w-full rounded-full ${
                  complexityNum >= threshold
                    ? "bg-ink"
                    : complexityNum >= Math.max(0, threshold - 0.1)
                      ? "bg-amber-500"
                      : "bg-emerald-500"
                }`}
              />
              <motion.div
                initial={{ left: "0%" }}
                animate={{ left: `${complexityNum * 100}%` }}
                transition={{ type: "spring", stiffness: 360, damping: 32 }}
                className="pointer-events-none absolute -top-0.5 h-3 w-3 -translate-x-1/2 rounded-full border-2 border-surface bg-ink shadow-sm"
              />
            </>
          )}
          {/* Profile threshold tick */}
          <div
            className="pointer-events-none absolute -top-1 h-4 w-[2px] -translate-x-1/2 rounded-full bg-ink-muted"
            style={{ left: `${threshold * 100}%` }}
            title={`${profile} cutoff: ${threshold.toFixed(2)}`}
          />
        </div>

        <div className="mt-1.5 flex items-center justify-between font-mono text-[10px] text-ink-faint">
          <span>fast</span>
          <span>
            {profile} threshold {threshold.toFixed(2)}
          </span>
          <span>frontier</span>
        </div>
      </section>

      {/* 3-Column Cost / Tokens / Overhead Summary Strip */}
      <section>
        <div className="px-5 pt-3 font-mono text-[10px] uppercase tracking-wider text-ink-faint">
          Summary
        </div>
        <dl className="grid grid-cols-3 divide-x divide-hairline">
          <div className="px-3 py-3 pl-5">
            <dt className="font-mono text-[10px] uppercase text-ink-faint">Cost Δ</dt>
            <dd
              className={`metric-num mt-1 text-sm font-semibold ${
                costSaved > 0 ? "text-positive" : "text-ink"
              }`}
            >
              {hasResponse ? (costSaved > 0 ? `-$${headers?.costSavedUsd}` : "$0.00") : "$0.00"}
            </dd>
          </div>
          <div className="px-3 py-3">
            <dt className="font-mono text-[10px] uppercase text-ink-faint">Tokens</dt>
            <dd
              className={`metric-num mt-1 text-sm font-semibold ${
                tokensSaved > 0 ? "text-positive" : "text-ink"
              }`}
            >
              {hasResponse ? (tokensSaved > 0 ? `-${tokensSaved}` : "0") : "0"}
            </dd>
          </div>
          <div className="px-3 py-3 pr-5">
            <dt className="font-mono text-[10px] uppercase text-ink-faint">Overhead</dt>
            <dd className="metric-num mt-1 text-sm font-semibold text-ink">
              {hasResponse && headers?.overheadMs ? `${headers.overheadMs}ms` : blockedBeforePipeline || unknownFailure ? "—" : "Ready"}
            </dd>
          </div>
        </dl>
      </section>

      {/* Collapsible Raw Headers Accordion */}
      {hasResponse && (
        <section>
          <button
            type="button"
            onClick={() => setHeadersOpen((v) => !v)}
            aria-expanded={headersOpen}
            className="flex w-full items-center justify-between px-5 py-3 text-left transition-colors hover:bg-subtle/60 focus:outline-none focus-visible:ring-1 focus-visible:ring-inset focus-visible:ring-hairline-strong"
          >
            <span className="font-mono text-[11px] font-medium text-ink-muted">
              Raw X-Bifrost-* Headers ({rawEntries.length})
            </span>
            <ChevronDown
              className={`h-3.5 w-3.5 text-ink-faint transition-transform duration-150 ${
                headersOpen ? "rotate-180 text-ink" : ""
              }`}
            />
          </button>

          <AnimatePresence initial={false}>
            {headersOpen && (
              <motion.div
                initial={{ height: 0, opacity: 0 }}
                animate={{ height: "auto", opacity: 1 }}
                exit={{ height: 0, opacity: 0 }}
                transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                className="overflow-hidden border-t border-hairline"
              >
                <div className="flex items-center justify-end border-b border-hairline bg-canvas/50 px-5 py-1.5">
                  <button
                    type="button"
                    onClick={() => void handleCopyJson()}
                    className="inline-flex items-center gap-1 rounded px-2 py-0.5 font-mono text-[10px] font-medium text-ink-muted transition-colors hover:bg-subtle hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
                  >
                    {copiedJson ? (
                      <>
                        <Check className="h-3 w-3 text-positive" />
                        Copied JSON
                      </>
                    ) : (
                      <>
                        <Copy className="h-3 w-3" />
                        Copy JSON
                      </>
                    )}
                  </button>
                </div>
                <div className="divide-y divide-hairline px-5 py-1">
                  {rawEntries.map(([label, value]) => (
                    <div
                      key={label}
                      className="flex items-center justify-between gap-3 py-1.5 font-mono text-[10.5px]"
                    >
                      <span className="truncate text-ink-faint">{label}</span>
                      <span
                        className={`shrink-0 tabular-nums ${
                          value ? "text-ink" : "text-ink-faint/60"
                        }`}
                      >
                        {value ?? "null"}
                      </span>
                    </div>
                  ))}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </section>
      )}
    </motion.div>
  );
}
