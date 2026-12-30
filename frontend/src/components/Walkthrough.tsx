import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ArrowRight, X } from "lucide-react";
import type { NavTab } from "./Sidebar";

export interface WalkthroughStep {
  id: string;
  selector: string;
  title: string;
  body: string;
}

const TAB_LABELS: Record<NavTab, string> = {
  overview: "Overview",
  playground: "Playground",
  traces: "Traces",
  keys: "API Keys",
};

const TAB_STEPS: Record<NavTab, WalkthroughStep[]> = {
  overview: [
    {
      id: "overview-kpis",
      selector: '[data-tour="overview-kpis"]',
      title: "Savings, cache & overhead KPIs",
      body: "Track simulated or live cost reduction, L1/L2 cache hit rate, tokens saved, and gateway overhead (avg, P95, TTFT) scoped to your active workspace.",
    },
    {
      id: "overview-charts",
      selector: '[data-tour="overview-charts"]',
      title: "Spend & traffic charts",
      body: "Compare total requests against L1/L2 cache hits over time, and spot shifts in cost savings across the selected date window.",
    },
    {
      id: "overview-router",
      selector: '[data-tour="overview-router"]',
      title: "ONNX router artifact",
      body: "Review the local classifier's feature dimensions, calibrated accuracy, and per-profile cutoffs that route prompts between fast and frontier models.",
    },
  ],
  playground: [
    {
      id: "pg-presets",
      selector: '[data-tour="starter-presets"]',
      title: "1-click starter presets",
      body: "Fire realistic prompts to test fast vs. frontier routing, semantic cache hits, compression, and PII redaction with zero API spend.",
    },
    {
      id: "pg-composer",
      selector: '[data-tour="composer-controls"]',
      title: "Model, profile & Pipeline Controls",
      body: "Pick a target model, tune the routing profile (eco to aggressive), or open Settings to toggle SSE streaming, cache bypass, and route pinning.",
    },
    {
      id: "pg-byok",
      selector: '[data-tour="playground-mode"]',
      title: "Live BYOK mode",
      body: "Switch from zero-spend Sandbox to Live mode by entering your own provider key in RAM. Keys are never logged or stored by Bifrost.",
    },
    {
      id: "pg-xray",
      selector: '[data-tour="pipeline-xray"]',
      title: "6-stage Pipeline X-Ray",
      body: "Select any assistant reply to inspect Guard, Redactor, Cache, Compressor, ONNX Router, and Upstream outcomes alongside raw X-Bifrost-* headers.",
    },
    {
      id: "pg-connect",
      selector: '[data-tour="connect-sdk"]',
      title: "Connect any SDK or agent",
      body: "Copy drop-in OpenAI-compatible snippets for Python, TypeScript, cURL, or agent frameworks pre-filled with your current model and profile.",
    },
  ],
  traces: [
    {
      id: "traces-filters",
      selector: '[data-tour="traces-filters"]',
      title: "Filter & search request logs",
      body: "Search across all stored traces by ID, model, or cache tier, and narrow results by routing profile or escalation status.",
    },
    {
      id: "traces-table",
      selector: '[data-tour="traces-table"]',
      title: "Request log table & detail drawer",
      body: "Review model downgrades, token savings, and overhead latency. Click any row to open its slide-over drawer with stage timings and compression diffs.",
    },
  ],
  keys: [
    {
      id: "keys-create",
      selector: '[data-tour="keys-create"]',
      title: "Mint scoped virtual keys",
      body: "In a private workspace, issue bf_live_* API keys with custom RPM rate limits and hard daily USD budget caps for apps or agents.",
    },
    {
      id: "keys-trust",
      selector: '[data-tour="keys-trust"]',
      title: "Active key counts & limits",
      body: "Track how many virtual keys are active versus revoked in this workspace. Sandbox keys stay read-only so shared demos cannot be disrupted.",
    },
    {
      id: "keys-table",
      selector: '[data-tour="keys-table"]',
      title: "SHA-256 prefixes & revocation",
      body: "Keys are shown once and stored strictly as SHA-256 hashes. Rotate or revoke any prefix to cut off access immediately with 401 responses.",
    },
  ],
};

interface WalkthroughProps {
  open: boolean;
  activeTab: NavTab;
  onClose: () => void;
}

interface SpotRect {
  top: number;
  left: number;
  width: number;
  height: number;
}

const PAD = 6;
const CARD_MAX_WIDTH = 348;
const CARD_MARGIN = 12;

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

function getVisibleTarget(selector: string): HTMLElement | null {
  if (typeof document === "undefined") return null;
  const el = document.querySelector(selector) as HTMLElement | null;
  if (!el) return null;
  const r = el.getBoundingClientRect();
  if (r.width <= 0 || r.height <= 0) return null;
  return el;
}

function getMountedSteps(tab: NavTab): WalkthroughStep[] {
  return TAB_STEPS[tab].filter((s) => getVisibleTarget(s.selector) !== null);
}

function computeCardPos(
  rect: SpotRect | null,
  cardWidth: number,
  cardHeight: number
): { x: number; y: number } {
  if (typeof window === "undefined") return { x: 0, y: 0 };
  const vw = window.innerWidth;
  const vh = window.innerHeight;

  if (!rect) {
    return {
      x: clamp((vw - cardWidth) / 2, CARD_MARGIN, vw - cardWidth - CARD_MARGIN),
      y: clamp((vh - cardHeight) / 2, CARD_MARGIN, vh - cardHeight - CARD_MARGIN),
    };
  }

  const spaceBelow = vh - (rect.top + rect.height);
  const spaceAbove = rect.top;
  const spaceLeft = rect.left;
  const spaceRight = vw - (rect.left + rect.width);

  let x: number;
  let y: number;

  if (spaceBelow >= cardHeight + 16) {
    y = rect.top + rect.height + 12;
    x = rect.left + rect.width / 2 - cardWidth / 2;
  } else if (spaceAbove >= cardHeight + 16) {
    y = rect.top - cardHeight - 12;
    x = rect.left + rect.width / 2 - cardWidth / 2;
  } else if (spaceLeft >= cardWidth + 24) {
    y = rect.top + 8;
    x = rect.left - cardWidth - 14;
  } else if (spaceRight >= cardWidth + 24) {
    y = rect.top + 8;
    x = rect.left + rect.width + 14;
  } else {
    y = vh - cardHeight - 16;
    x = (vw - cardWidth) / 2;
  }

  return {
    x: clamp(Math.round(x), CARD_MARGIN, Math.max(CARD_MARGIN, vw - cardWidth - CARD_MARGIN)),
    y: clamp(Math.round(y), CARD_MARGIN, Math.max(CARD_MARGIN, vh - cardHeight - CARD_MARGIN)),
  };
}

export function Walkthrough({ open, activeTab, onClose }: WalkthroughProps) {
  const [stepIdx, setStepIdx] = useState(0);
  const [visibleSteps, setVisibleSteps] = useState<WalkthroughStep[]>([]);
  const [rect, setRect] = useState<SpotRect | null>(null);
  const [cardHeight, setCardHeight] = useState(176);
  const [cardWidth, setCardWidth] = useState(CARD_MAX_WIDTH);
  const cardRef = useRef<HTMLDivElement | null>(null);
  const rafRef = useRef<number | null>(null);
  const lastScrolledIdRef = useRef<string | null>(null);

  const safeIdx = visibleSteps.length > 0 ? Math.min(stepIdx, visibleSteps.length - 1) : 0;
  const step = visibleSteps[safeIdx] ?? null;

  const markSeenAndClose = useCallback(() => {
    try {
      window.localStorage.setItem("bifrost_tour_seen", "1");
    } catch {
      // Ignore storage errors (private browsing)
    }
    setStepIdx(0);
    lastScrolledIdRef.current = null;
    onClose();
  }, [onClose]);

  const syncLayout = useCallback(
    (allowScroll = false) => {
      if (!open) return;
      const vw = window.innerWidth;
      setCardWidth(Math.min(CARD_MAX_WIDTH, vw - CARD_MARGIN * 2));

      const mounted = getMountedSteps(activeTab);
      if (mounted.length === 0) {
        setVisibleSteps([]);
        setRect(null);
        return;
      }

      setVisibleSteps((prev) => {
        if (prev.length === mounted.length && prev.every((s, i) => s.id === mounted[i].id)) {
          return prev;
        }
        return mounted;
      });

      const current = mounted[Math.min(stepIdx, mounted.length - 1)];
      const el = getVisibleTarget(current.selector);
      if (!el) {
        setRect(null);
        return;
      }

      const r = el.getBoundingClientRect();
      if (allowScroll && lastScrolledIdRef.current !== current.id) {
        lastScrolledIdRef.current = current.id;
        const outsideViewport =
          r.top < 16 ||
          r.bottom > window.innerHeight - 16 ||
          r.left < 16 ||
          r.right > window.innerWidth - 16;
        if (outsideViewport) {
          el.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "nearest" });
        }
      }

      setRect({
        top: Math.round(r.top - PAD),
        left: Math.round(r.left - PAD),
        width: Math.round(r.width + PAD * 2),
        height: Math.round(r.height + PAD * 2),
      });
    },
    [open, activeTab, stepIdx]
  );

  // Reset step when opened or tab changes
  useEffect(() => {
    if (!open) {
      lastScrolledIdRef.current = null;
      return;
    }
    setStepIdx(0);
    lastScrolledIdRef.current = null;
  }, [open, activeTab]);

  // Measure target when opened, tab changes, or step changes; close cleanly if no targets exist
  useEffect(() => {
    if (!open) return;

    const timer = window.setTimeout(() => {
      const mounted = getMountedSteps(activeTab);
      if (mounted.length === 0) {
        markSeenAndClose();
        return;
      }
      syncLayout(true);
    }, 60);

    const scheduleMeasure = () => {
      if (rafRef.current !== null) return;
      rafRef.current = window.requestAnimationFrame(() => {
        rafRef.current = null;
        syncLayout(false);
      });
    };

    window.addEventListener("resize", scheduleMeasure, { passive: true });
    window.addEventListener("scroll", scheduleMeasure, { passive: true, capture: true });

    return () => {
      window.clearTimeout(timer);
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
        rafRef.current = null;
      }
      window.removeEventListener("resize", scheduleMeasure);
      window.removeEventListener("scroll", scheduleMeasure, true);
    };
  }, [open, activeTab, stepIdx, syncLayout, markSeenAndClose]);

  // Keep measured card height in sync for accurate edge-clamping
  useLayoutEffect(() => {
    if (!open || !cardRef.current) return;
    const h = cardRef.current.offsetHeight;
    if (h > 0 && h !== cardHeight) {
      setCardHeight(h);
    }
  }, [open, step?.id, cardWidth, cardHeight]);

  const handleNext = useCallback(() => {
    if (safeIdx < visibleSteps.length - 1) {
      setStepIdx(safeIdx + 1);
    } else {
      markSeenAndClose();
    }
  }, [safeIdx, visibleSteps.length, markSeenAndClose]);

  const handleBack = useCallback(() => {
    if (safeIdx > 0) {
      setStepIdx(safeIdx - 1);
    }
  }, [safeIdx]);

  // Keyboard navigation: ArrowRight/Enter (Next/Done), ArrowLeft (Back), Escape (Close)
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Escape") {
        e.preventDefault();
        markSeenAndClose();
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        handleNext();
      } else if (e.key === "Enter") {
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag === "BUTTON" || tag === "A" || tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") {
          return;
        }
        e.preventDefault();
        handleNext();
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        handleBack();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, handleNext, handleBack, markSeenAndClose]);

  const cardPos = useMemo(
    () => computeCardPos(rect, cardWidth, cardHeight),
    [rect, cardWidth, cardHeight]
  );

  if (!open || !step) return null;

  const progressScale = (safeIdx + 1) / visibleSteps.length;
  const isLast = safeIdx === visibleSteps.length - 1;

  return (
    <div
      className="fixed inset-0 z-[55]"
      role="dialog"
      aria-modal="true"
      aria-label={`${TAB_LABELS[activeTab]} Guide`}
    >
      {/* Static low-cost dark scrim with SVG cutout mask (no 9999px box-shadow, no animated blur) */}
      <div onClick={markSeenAndClose} className="animate-backdrop-in fixed inset-0">
        {rect ? (
          <svg
            aria-hidden="true"
            className="h-full w-full"
            width="100%"
            height="100%"
          >
            <defs>
              <mask id="bifrost-tour-mask">
                <rect x="0" y="0" width="100%" height="100%" fill="white" />
                <rect
                  x="0"
                  y="0"
                  width={rect.width}
                  height={rect.height}
                  rx="12"
                  fill="black"
                  className="tour-gpu-pos"
                  style={{ transform: `translate3d(${rect.left}px, ${rect.top}px, 0)` }}
                />
              </mask>
            </defs>
            <rect
              x="0"
              y="0"
              width="100%"
              height="100%"
              fill="rgba(0, 0, 0, 0.55)"
              mask="url(#bifrost-tour-mask)"
            />
          </svg>
        ) : (
          <div className="h-full w-full bg-black/55" />
        )}
      </div>

      {/* Lightweight GPU-positioned highlight ring */}
      {rect && (
        <div
          aria-hidden="true"
          className="tour-gpu-pos pointer-events-none fixed left-0 top-0 rounded-xl ring-2 ring-emerald-500/80"
          style={{
            width: `${rect.width}px`,
            height: `${rect.height}px`,
            transform: `translate3d(${rect.left}px, ${rect.top}px, 0)`,
          }}
        />
      )}

      {/* GPU-positioned popover card */}
      <div
        ref={cardRef}
        className="tour-gpu-pos fixed left-0 top-0 z-10 overflow-hidden rounded-xl border border-zinc-200 bg-white shadow-2xl shadow-black/25 dark:border-white/[0.08] dark:bg-[#111215] dark:shadow-black/50"
        style={{
          width: `${cardWidth}px`,
          transform: `translate3d(${cardPos.x}px, ${cardPos.y}px, 0)`,
        }}
      >
        {/* Slim 2px top progress track */}
        <div className="h-[2px] w-full bg-zinc-200/80 dark:bg-white/[0.06]">
          <div
            className="h-full w-full origin-left bg-emerald-500 transition-transform duration-200 ease-out"
            style={{ transform: `scaleX(${progressScale})` }}
          />
        </div>

        <div className="p-4">
          {/* Quiet header row */}
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="text-[11px] font-medium text-emerald-600 dark:text-emerald-400">
                {TAB_LABELS[activeTab]} Guide
              </span>
              <span className="text-xs tabular-nums text-zinc-500">
                {safeIdx + 1} of {visibleSteps.length}
              </span>
            </div>
            <button
              type="button"
              onClick={markSeenAndClose}
              aria-label="Close guide"
              className="rounded-md p-1 text-zinc-500 transition-colors hover:bg-zinc-100 hover:text-zinc-900 focus:outline-none focus-visible:ring-1 focus-visible:ring-emerald-500/50 dark:hover:bg-white/[0.06] dark:hover:text-zinc-100"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          {/* Step copy keyed by step.id for snappy directional fade+slide */}
          <div key={step.id} className="animate-tour-step-in mt-3">
            <h3 className="text-[13.5px] font-medium tracking-[-0.01em] text-zinc-900 dark:text-zinc-100">
              {step.title}
            </h3>
            <p className="mt-1.5 text-xs leading-relaxed text-zinc-600 dark:text-zinc-400">
              {step.body}
            </p>
          </div>

          {/* Footer */}
          <div className="mt-4 flex items-center justify-between gap-2">
            <button
              type="button"
              onClick={markSeenAndClose}
              className="rounded px-1 py-0.5 text-xs text-zinc-500 transition-colors hover:text-zinc-900 focus:outline-none focus-visible:ring-1 focus-visible:ring-emerald-500/50 dark:hover:text-zinc-200"
            >
              Skip
            </button>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={safeIdx === 0}
                onClick={handleBack}
                aria-label="Previous step"
                className="btn-secondary inline-flex items-center gap-1 px-2.5 py-1 text-xs active:scale-[0.98]"
              >
                <ArrowLeft className="h-3 w-3" />
                Back
              </button>
              <button
                type="button"
                onClick={handleNext}
                className="btn-primary inline-flex items-center gap-1 px-2.5 py-1 text-xs active:scale-[0.98]"
              >
                {isLast ? (
                  "Done"
                ) : (
                  <>
                    Next
                    <ArrowRight className="h-3 w-3" />
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
