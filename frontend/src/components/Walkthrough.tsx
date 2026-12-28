import { useCallback, useEffect, useState } from "react";
import { ArrowLeft, ArrowRight, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { NavTab } from "./Sidebar";

export interface WalkthroughStep {
  selector?: string;
  title: string;
  body: string;
  requiresPlayground?: boolean;
}

export type WalkthroughMode = "tab" | "full";

const TAB_LABELS: Record<NavTab, string> = {
  overview: "Overview",
  playground: "Playground",
  traces: "Traces",
  keys: "Virtual Keys",
};

const TAB_STEPS: Record<NavTab, WalkthroughStep[]> = {
  overview: [
    {
      selector: '[data-tour="overview-banner"]',
      title: "How Bifrost saves spend",
      body: "Bifrost sits between your app and LLM providers as an OpenAI-compatible proxy. Every request runs through PII Redaction → L1/L2 Semantic Cache → Token Compression → ONNX Fast/Frontier Routing.",
    },
    {
      selector: '[data-tour="overview-kpis"]',
      title: "Track real savings & latency",
      body: "Monitor Cost Reduction, L1/L2 Cache Hit Rate, Tokens Saved, and Gateway Overhead (avg, P95, TTFT) scoped strictly to your active workspace.",
    },
    {
      selector: '[data-tour="overview-router"]',
      title: "Inspect the ONNX router",
      body: "The local ONNX classifier scores prompt complexity using bge-small embeddings + structural features to decide fast vs. frontier cutoffs per profile.",
    },
  ],
  playground: [
    {
      selector: '[data-tour="starter-presets"]',
      title: "Fire a 1-click preset",
      body: "Test fast vs. frontier routing, semantic cache hits, aggressive token compression, and automatic PII redaction right inside Sandbox mode.",
      requiresPlayground: true,
    },
    {
      selector: '[data-tour="composer-controls"]',
      title: "Model, profile & BYOK settings",
      body: "Choose your target model, switch routing profiles (eco, balanced, quality, aggressive), or open Settings for SSE, cache bypass, and RAM-only BYOK keys.",
      requiresPlayground: true,
    },
    {
      selector: '[data-tour="pipeline-xray"]',
      title: "Watch the 6-stage Pipeline X-Ray",
      body: "Click any assistant turn to inspect its Guard, Redactor, Semantic Cache, Compressor, ONNX Router, and Upstream outcomes alongside raw X-Bifrost-* headers.",
      requiresPlayground: true,
    },
  ],
  traces: [
    {
      selector: '[data-tour="traces-filters"]',
      title: "Filter & search request logs",
      body: "Slice logs by trace ID, model name, cache tier (L1 / L2 / Miss), routing profile, or escalated requests.",
    },
    {
      selector: '[data-tour="traces-table"]',
      title: "Spot downgrades & savings",
      body: "Scan model transitions (e.g. gpt-4o → gpt-4o-mini), token reduction percentages, USD saved, and proportional overhead latency bars.",
    },
    {
      title: "Open any row for its waterfall",
      body: "Click any trace row to open the slide-over inspector showing a Gantt-style stage latency waterfall, redacted entity tags, and side-by-side compression diffs.",
    },
  ],
  keys: [
    {
      selector: '[data-tour="keys-create"]',
      title: "Mint scoped virtual keys",
      body: "Issue bf_live_* API keys with custom per-minute RPM limits and hard daily USD budget caps for apps or AI agents.",
    },
    {
      selector: '[data-tour="keys-trust"]',
      title: "Zero plaintext secret storage",
      body: "Raw virtual keys are shown once and stored strictly as SHA-256 hashes. Prompts are PII-redacted before caching or persistence.",
    },
    {
      selector: '[data-tour="keys-table"]',
      title: "Audit & revoke instantly",
      body: "Track active vs. revoked prefixes, rate limits, and daily budgets. Revoking a key immediately returns 401 on subsequent proxy requests.",
    },
  ],
};

const FULL_STEPS: WalkthroughStep[] = [
  {
    selector: '[data-tour="starter-presets"]',
    title: "Try a 1-click starter preset",
    body: "Fire realistic prompts to test fast vs. frontier routing, semantic caching, aggressive token compression, and PII redaction with zero API spend.",
    requiresPlayground: true,
  },
  {
    selector: '[data-tour="composer-controls"]',
    title: "Switch model & routing profile",
    body: "Pick your frontier model, tune the ONNX router threshold (eco, balanced, quality, aggressive), or open Settings for SSE, cache bypass, and in-memory BYOK.",
    requiresPlayground: true,
  },
  {
    selector: '[data-tour="pipeline-xray"]',
    title: "Watch decisions in Pipeline X-Ray",
    body: "Every request traces through 6 stages: Guard, Redactor, Semantic Cache, Compressor, ONNX Router, and Upstream. Inspect live scores, savings, and raw headers.",
    requiresPlayground: true,
  },
  {
    selector: '[data-tour="connect-sdk"]',
    title: "Plug any AI agent into Bifrost",
    body: "Open Connect SDK for drop-in Python, TypeScript, cURL, LangChain, and CrewAI snippets pre-filled with your selected model and profile.",
    requiresPlayground: true,
  },
  {
    selector: '[data-tour="nav-traces"]',
    title: "Inspect waterfalls & mint keys",
    body: "Drill into full stage latency waterfalls and compression diffs in Traces, then mint SHA-256-hashed virtual keys with RPM and daily budget caps.",
  },
];

interface WalkthroughProps {
  open: boolean;
  activeTab: NavTab;
  mode: WalkthroughMode;
  onModeChange: (mode: WalkthroughMode) => void;
  onClose: () => void;
  onEnsurePlayground: () => void;
}

interface SpotRect {
  top: number;
  left: number;
  width: number;
  height: number;
}

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

export function Walkthrough({
  open,
  activeTab,
  mode,
  onModeChange,
  onClose,
  onEnsurePlayground,
}: WalkthroughProps) {
  const [stepIdx, setStepIdx] = useState(0);
  const [rect, setRect] = useState<SpotRect | null>(null);

  const steps = mode === "full" ? FULL_STEPS : TAB_STEPS[activeTab];
  const safeIdx = Math.min(stepIdx, steps.length - 1);
  const step = steps[safeIdx];

  useEffect(() => {
    if (open) {
      setStepIdx(0);
    }
  }, [open, mode, activeTab]);

  const markSeenAndClose = useCallback(() => {
    try {
      window.localStorage.setItem("bifrost_tour_seen", "1");
    } catch {
      // Ignore storage errors (private browsing)
    }
    setStepIdx(0);
    onClose();
  }, [onClose]);

  const measureTarget = useCallback(() => {
    if (!step.selector) {
      setRect(null);
      return;
    }
    const el = document.querySelector(step.selector) as HTMLElement | null;
    if (!el) {
      setRect(null);
      return;
    }
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) {
      setRect(null);
      return;
    }
    setRect({
      top: r.top - 6,
      left: r.left - 6,
      width: r.width + 12,
      height: r.height + 12,
    });
  }, [step.selector]);

  useEffect(() => {
    if (!open) return;
    if (step.requiresPlayground) {
      onEnsurePlayground();
    }
    const timer = window.setTimeout(measureTarget, 220);
    const onResizeOrScroll = () => measureTarget();
    window.addEventListener("resize", onResizeOrScroll);
    window.addEventListener("scroll", onResizeOrScroll, true);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener("resize", onResizeOrScroll);
      window.removeEventListener("scroll", onResizeOrScroll, true);
    };
  }, [open, step, measureTarget, onEnsurePlayground]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        markSeenAndClose();
      } else if (e.key === "ArrowRight") {
        if (safeIdx < steps.length - 1) setStepIdx(safeIdx + 1);
        else markSeenAndClose();
      } else if (e.key === "ArrowLeft" && safeIdx > 0) {
        setStepIdx(safeIdx - 1);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, safeIdx, steps.length, markSeenAndClose]);

  const cardWidth = 360;
  const cardHeight = 225;
  let cardStyle: React.CSSProperties = {
    top: "50%",
    left: "50%",
    transform: "translate(-50%, -50%)",
  };

  if (rect && typeof window !== "undefined") {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const safeWidth = Math.min(cardWidth, vw - 24);
    const spaceBelow = vh - (rect.top + rect.height);
    const spaceAbove = rect.top;
    const spaceLeft = rect.left;
    const spaceRight = vw - (rect.left + rect.width);

    let top: number;
    let left: number;

    if (spaceBelow >= cardHeight + 16) {
      top = rect.top + rect.height + 12;
      left = clamp(rect.left + rect.width / 2 - safeWidth / 2, 12, vw - safeWidth - 12);
    } else if (spaceAbove >= cardHeight + 16) {
      top = rect.top - cardHeight - 12;
      left = clamp(rect.left + rect.width / 2 - safeWidth / 2, 12, vw - safeWidth - 12);
    } else if (spaceLeft >= safeWidth + 24) {
      top = clamp(rect.top + 12, 12, vh - cardHeight - 12);
      left = rect.left - safeWidth - 14;
    } else if (spaceRight >= safeWidth + 24) {
      top = clamp(rect.top + 12, 12, vh - cardHeight - 12);
      left = rect.left + rect.width + 14;
    } else {
      top = clamp(vh - cardHeight - 16, 12, vh - cardHeight - 12);
      left = clamp(vw / 2 - safeWidth / 2, 12, vw - safeWidth - 12);
    }

    cardStyle = {
      top: clamp(top, 12, vh - cardHeight - 12),
      left,
      width: safeWidth,
    };
  }

  return (
    <AnimatePresence>
      {open && (
        <div
          className="fixed inset-0 z-[55]"
          role="dialog"
          aria-modal="true"
          aria-label="Interactive walkthrough"
        >
          {rect ? (
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.16 }}
              onClick={markSeenAndClose}
              className="fixed rounded-xl ring-2 ring-emerald-500/80 transition-all duration-200"
              style={{
                top: rect.top,
                left: rect.left,
                width: rect.width,
                height: rect.height,
                boxShadow: "0 0 0 9999px rgba(0, 0, 0, 0.56)",
              }}
            />
          ) : (
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.16 }}
              onClick={markSeenAndClose}
              className="fixed inset-0 bg-black/55"
            />
          )}

          <motion.div
            key={`${mode}-${activeTab}-${safeIdx}`}
            initial={{ opacity: 0, y: 8, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 6, scale: 0.98 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            style={cardStyle}
            className="fixed z-10 w-[360px] max-w-[calc(100vw-24px)] rounded-xl border border-hairline-strong bg-surface p-4 shadow-2xl shadow-black/35"
          >
            {/* Mode Switcher Pill: Current Tab (3) vs Full 5-Step Tour */}
            <div className="flex items-center justify-between gap-2">
              <div className="flex rounded-full border border-hairline bg-canvas p-0.5">
                <button
                  type="button"
                  onClick={() => onModeChange("tab")}
                  className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-medium transition-colors ${
                    mode === "tab"
                      ? "bg-action text-action-ink"
                      : "text-ink-muted hover:text-ink"
                  }`}
                >
                  {TAB_LABELS[activeTab]} (3)
                </button>
                <button
                  type="button"
                  onClick={() => onModeChange("full")}
                  className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-medium transition-colors ${
                    mode === "full"
                      ? "bg-action text-action-ink"
                      : "text-ink-muted hover:text-ink"
                  }`}
                >
                  Full 5-Step Tour
                </button>
              </div>
              <button
                type="button"
                onClick={markSeenAndClose}
                aria-label="Close walkthrough"
                className="rounded p-1 text-ink-faint transition-colors hover:bg-subtle hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="mt-3 flex items-center gap-2">
              <span className="rounded border border-hairline bg-canvas px-1.5 py-0.5 font-mono text-[10px] font-medium tabular-nums text-ink-muted">
                {safeIdx + 1} / {steps.length}
              </span>
              <h3 className="text-sm font-semibold tracking-tight text-ink">{step.title}</h3>
            </div>
            <p className="mt-1.5 text-xs leading-relaxed text-ink-muted">{step.body}</p>

            <div className="mt-4 flex items-center justify-between gap-2">
              <button
                type="button"
                onClick={markSeenAndClose}
                className="rounded px-1 py-0.5 font-mono text-[11px] text-ink-faint transition-colors hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
              >
                Close
              </button>

              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={safeIdx === 0}
                  onClick={() => setStepIdx(Math.max(0, safeIdx - 1))}
                  aria-label="Previous step"
                  className="btn-secondary inline-flex items-center gap-1 px-2.5 py-1 text-xs disabled:opacity-40"
                >
                  <ArrowLeft className="h-3 w-3" />
                  Back
                </button>
                <button
                  type="button"
                  onClick={() => {
                    if (safeIdx < steps.length - 1) setStepIdx(safeIdx + 1);
                    else markSeenAndClose();
                  }}
                  className="btn-primary inline-flex items-center gap-1 px-2.5 py-1 text-xs"
                >
                  {safeIdx < steps.length - 1 ? (
                    <>
                      Next
                      <ArrowRight className="h-3 w-3" />
                    </>
                  ) : (
                    "Done"
                  )}
                </button>
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
