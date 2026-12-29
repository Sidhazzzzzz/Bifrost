import { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUp,
  Check,
  Copy,
  HelpCircle,
  Loader2,
  Lock,
  PanelRight,
  SlidersHorizontal,
  Sparkles,
  Square,
  SquarePen,
  Terminal,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import {
  ApiError,
  runChatCompletion,
  type BifrostHeaders,
  type BifrostProfile,
  type ChatMessage,
} from "../lib/api";
import { BifrostMark } from "../components/Sidebar";
import { useToast } from "../components/Toast";
import { Badge, CacheBadge } from "../components/Badge";
import { PipelineXRay } from "../components/PipelineXRay";
import { Select, type SelectOption } from "../components/ui/Select";
import { Switch } from "../components/ui/Switch";

const MODEL_OPTIONS: SelectOption<string>[] = [
  {
    value: "gpt-4o",
    label: "gpt-4o",
    badge: "OpenAI",
    badgeTone: "neutral",
    hint: "Frontier · $2.50 / $10.00 per 1M · fast → gpt-4o-mini",
  },
  {
    value: "claude-sonnet-5-6",
    label: "claude-sonnet-5-6",
    badge: "Anthropic",
    badgeTone: "neutral",
    hint: "Frontier · $2.00 / $10.00 per 1M · fast → claude-haiku-5-5",
  },
  {
    value: "gemini-2.5-pro",
    label: "gemini-2.5-pro",
    badge: "Google",
    badgeTone: "neutral",
    hint: "Frontier · $1.25 / $10.00 per 1M · fast → flash",
  },
  {
    value: "sandbox-frontier",
    label: "sandbox-frontier",
    badge: "Sandbox",
    badgeTone: "emerald",
    hint: "Local mock · $0 spend · fast → sandbox-fast",
  },
];

const PROFILES: BifrostProfile[] = ["eco", "balanced", "quality", "aggressive"];

interface StarterPreset {
  id: string;
  label: string;
  badge: string;
  badgeTone: "emerald" | "amber" | "neutral";
  desc: string;
  prompt: string;
  profile: BifrostProfile;
}

const STARTER_CARDS: StarterPreset[] = [
  {
    id: "simple-qa",
    label: "Simple QA → Fast",
    badge: "eco / balanced",
    badgeTone: "emerald",
    desc: "Routes a lightweight factual query to the fast tier.",
    prompt: "What is the capital of Japan? Answer in one short sentence.",
    profile: "balanced",
  },
  {
    id: "complex-proof",
    label: "Complex Proof → Frontier",
    badge: "frontier",
    badgeTone: "neutral",
    desc: "Triggers high complexity scoring and keeps the frontier model.",
    prompt:
      "Prove rigorously that the halting problem is undecidable using diagonalization, then design a bounded static-analysis approximation for a distributed task scheduler and analyze its false-positive trade-offs.",
    profile: "balanced",
  },
  {
    id: "verbose-compress",
    label: "Verbose Prompt → Compress",
    badge: "aggressive",
    badgeTone: "emerald",
    desc: "Strips filler phrasing while preserving technical constraints.",
    prompt:
      "Hello there! I really hope you are doing well today. Could you please maybe basically just kind of help me summarize the really very important key differences between TCP and UDP in networking? Actually, I would literally appreciate it so much if you could keep it super concise and clear with bullet points. Thank you very much in advance!",
    profile: "aggressive",
  },
  {
    id: "pii-redaction",
    label: "PII Redaction",
    badge: "guard",
    badgeTone: "amber",
    desc: "Scrubs API keys, emails, and phone numbers before dispatch.",
    prompt:
      "Debug why our webhook failed for alice.smith@example.com (phone +1-415-555-0192). Auth used " +
      "sk-" +
      "proj-1234567890abcdefghijklmnopqrstuvwxyz1234567890 and test key " +
      "AIza" +
      "SyD1234567890abcdefghijklmnopqrstuvwxyz.",
    profile: "balanced",
  },
];

const PARAPHRASE_PRESET: StarterPreset = {
  id: "paraphrase-l2",
  label: "Paraphrase L2",
  badge: "L2 cache",
  badgeTone: "emerald",
  desc: "Tests semantic cache hit against Simple QA.",
  prompt: "Tell me Japan's capital city in a single brief sentence.",
  profile: "balanced",
};

interface ThreadMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  profile: BifrostProfile;
  modelRequested: string;
  headers: BifrostHeaders | null;
  elapsedMs: number | null;
  error: string | null;
  errorStatus?: number | null;
  stopped: boolean;
  streaming: boolean;
}

function makeId(): string {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function formatInlineFooter(msg: ThreadMessage): string[] {
  const h = msg.headers;
  if (!h) return [];
  const parts: string[] = [];
  if (h.modelServed) parts.push(h.modelServed);

  if (h.cache === "L1_EXACT") {
    parts.push("L1 exact");
  } else if (h.cache === "L2_SEMANTIC") {
    const pct = h.similarity ? `${Math.round(Number(h.similarity) * 100)}%` : "";
    parts.push(pct ? `L2 ${pct}` : "L2 hit");
  } else if (h.cache === "BYPASS") {
    parts.push("Bypass");
  }

  if (h.overheadMs) parts.push(`${h.overheadMs}ms`);

  const costSaved = h.costSavedUsd ? Number(h.costSavedUsd) : 0;
  if (costSaved > 0) parts.push(`-$${h.costSavedUsd}`);

  const tokSaved = h.tokensSaved ? Number(h.tokensSaved) : 0;
  if (tokSaved > 0) parts.push(`${tokSaved} tok saved`);

  return parts;
}

export interface PlaygroundPageProps {
  isActive?: boolean;
  model: string;
  onModelChange: (model: string) => void;
  profile: BifrostProfile;
  onProfileChange: (profile: BifrostProfile) => void;
  onOpenConnect: () => void;
  onOpenGuide: () => void;
  resetSignal: number;
  sandboxMode?: boolean;
}

export function PlaygroundPage({
  isActive = true,
  model,
  onModelChange,
  profile,
  onProfileChange,
  onOpenConnect,
  onOpenGuide,
  resetSignal,
  sandboxMode = true,
}: PlaygroundPageProps) {
  const { toast } = useToast();

  // Request toggles
  const [stream, setStream] = useState<boolean>(true);
  const [cacheBypass, setCacheBypass] = useState<boolean>(false);
  const [routePin, setRoutePin] = useState<boolean>(false);

  // Strictly in React memory state — NEVER persisted to localStorage/sessionStorage.
  const [providerKey, setProviderKey] = useState<string>("");
  const [upstreamUrl, setUpstreamUrl] = useState<string>("");

  // Popovers & layout
  const [settingsOpen, setSettingsOpen] = useState<boolean>(false);
  const [railOpen, setRailOpen] = useState<boolean>(true);
  const [mobileRailOpen, setMobileRailOpen] = useState<boolean>(false);

  // Conversation state
  const [messages, setMessages] = useState<ThreadMessage[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [input, setInput] = useState<string>("");
  const [running, setRunning] = useState<boolean>(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);
  const settingsRef = useRef<HTMLDivElement | null>(null);
  const providerKeyInputRef = useRef<HTMLInputElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const shouldAutoScrollRef = useRef<boolean>(true);
  const threadEndRef = useRef<HTMLDivElement | null>(null);
  const lastResetRef = useRef<number>(resetSignal);

  const byokActive = Boolean(providerKey.trim());
  const isLiveMode = byokActive || !sandboxMode;
  const hasSettingsDot = byokActive || cacheBypass || routePin || !stream;

  const estTokens = useMemo(
    () => (input.length > 0 ? Math.max(1, Math.ceil(input.length / 4)) : 0),
    [input]
  );

  // Abort any in-flight stream on unmount
  useEffect(() => () => abortRef.current?.abort(), []);

  // External reset trigger (from CommandPalette)
  useEffect(() => {
    if (resetSignal !== lastResetRef.current) {
      lastResetRef.current = resetSignal;
      abortRef.current?.abort();
      setMessages([]);
      setSelectedId(null);
      setInput("");
      setRunning(false);
    }
  }, [resetSignal]);

  // Close settings popover on outside click / Escape
  useEffect(() => {
    if (!settingsOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (settingsRef.current && !settingsRef.current.contains(e.target as Node)) {
        setSettingsOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setSettingsOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [settingsOpen]);

  // Close mobile X-Ray drawer on Escape
  useEffect(() => {
    if (!mobileRailOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMobileRailOpen(false);
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [mobileRailOpen]);

  // Auto-resize composer textarea
  useEffect(() => {
    if (!isActive) return;
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    if (el.scrollHeight > 0) {
      el.style.height = `${Math.min(el.scrollHeight, 200)}px`;
    }
  }, [input, isActive]);

  // Keep thread scrolled to latest token only when user is already near the bottom
  useEffect(() => {
    if (!shouldAutoScrollRef.current) return;
    threadEndRef.current?.scrollIntoView({ behavior: running ? "auto" : "smooth", block: "end" });
  }, [messages, running]);

  const assistantMessages = useMemo(
    () => messages.filter((m) => m.role === "assistant"),
    [messages]
  );

  const inspectedMessage = useMemo(() => {
    if (selectedId) {
      const found = assistantMessages.find((m) => m.id === selectedId);
      if (found) return found;
    }
    return assistantMessages[assistantMessages.length - 1] ?? null;
  }, [assistantMessages, selectedId]);

  const inspectedTurnNumber = useMemo(() => {
    if (!inspectedMessage) return null;
    const idx = assistantMessages.findIndex((m) => m.id === inspectedMessage.id);
    return idx >= 0 ? idx + 1 : null;
  }, [assistantMessages, inspectedMessage]);

  const sendMessage = async (
    rawText: string,
    overrideProfile?: BifrostProfile,
    options?: { singleTurn?: boolean }
  ) => {
    const text = rawText.trim();
    if (!text || running) return;
    shouldAutoScrollRef.current = true;

    const effectiveProfile = overrideProfile ?? profile;
    if (overrideProfile) onProfileChange(overrideProfile);

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    const userMsg: ThreadMessage = {
      id: makeId(),
      role: "user",
      content: text,
      profile: effectiveProfile,
      modelRequested: model,
      headers: null,
      elapsedMs: null,
      error: null,
      stopped: false,
      streaming: false,
    };

    const assistantId = makeId();
    const assistantPlaceholder: ThreadMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      profile: effectiveProfile,
      modelRequested: model,
      headers: null,
      elapsedMs: null,
      error: null,
      stopped: false,
      streaming: true,
    };

    const history: ChatMessage[] = options?.singleTurn
      ? [{ role: "user", content: text }]
      : [
          ...messages
            .filter((m) => !m.error && m.content.trim().length > 0)
            .map((m) => ({ role: m.role, content: m.content })),
          { role: "user", content: text },
        ];

    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);
    setSelectedId(assistantId);
    setInput("");
    setRunning(true);

    const start = performance.now();

    try {
      await runChatCompletion(
        {
          model,
          messages: history,
          profile: effectiveProfile,
          stream,
          cacheBypass,
          routePin,
          providerKey: providerKey.trim() || undefined,
          upstreamUrl: upstreamUrl.trim() || undefined,
        },
        {
          signal: controller.signal,
          onHeaders: (hdr) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, headers: hdr } : m))
            );
          },
          onChunk: (delta) => {
            setMessages((prev) =>
              prev.map((m) => (m.id === assistantId ? { ...m, content: m.content + delta } : m))
            );
          },
          onDone: () => {
            const elapsed = performance.now() - start;
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId ? { ...m, elapsedMs: elapsed, streaming: false } : m
              )
            );
          },
        }
      );
    } catch (err) {
      const elapsed = performance.now() - start;
      if (controller.signal.aborted) {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, elapsedMs: elapsed, streaming: false, stopped: true }
              : m
          )
        );
      } else {
        const msg = err instanceof Error ? err.message : "Request failed";
        const errStatus = err instanceof ApiError ? err.status : null;
        toast(msg, "error");
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? { ...m, elapsedMs: elapsed, streaming: false, error: msg, errorStatus: errStatus }
              : m
          )
        );
      }
    } finally {
      if (abortRef.current === controller) {
        setRunning(false);
      }
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
  };

  const handleNewChat = () => {
    abortRef.current?.abort();
    setMessages([]);
    setSelectedId(null);
    setInput("");
    setRunning(false);
    textareaRef.current?.focus();
  };

  const handleCopy = async (id: string, content: string) => {
    try {
      await navigator.clipboard.writeText(content);
      setCopiedId(id);
      toast("Response copied", "success");
      window.setTimeout(() => setCopiedId(null), 1600);
    } catch {
      toast("Clipboard copy failed", "error");
    }
  };

  const handleToggleInspector = () => {
    if (window.matchMedia("(min-width: 1024px)").matches) {
      setRailOpen((v) => !v);
    } else {
      setMobileRailOpen((v) => !v);
    }
  };

  const openByokSettings = () => {
    setSettingsOpen(true);
    window.setTimeout(() => providerKeyInputRef.current?.focus(), 0);
  };

  const xRayProps = {
    headers: inspectedMessage?.headers ?? null,
    modelRequested: inspectedMessage?.modelRequested ?? model,
    profile: inspectedMessage?.profile ?? profile,
    stream,
    cacheBypass,
    routePin,
    byokActive,
    streaming: inspectedMessage?.streaming ?? false,
    turnNumber: inspectedTurnNumber,
    error: inspectedMessage?.error ?? null,
    errorStatus: inspectedMessage?.errorStatus ?? null,
    stopped: inspectedMessage?.stopped ?? false,
    elapsedMs: inspectedMessage?.elapsedMs ?? null,
  };

  return (
    <div className="flex h-[calc(100dvh-3rem)] overflow-hidden lg:h-dvh">
      {/* Main Chat Column */}
      <div className="flex min-w-0 flex-1 flex-col bg-canvas">
        {/* Clean Single-Row 48px Top Bar */}
        <header className="flex h-12 shrink-0 items-center justify-between gap-2 border-b border-hairline bg-surface px-3 sm:px-4">
          <div className="flex min-w-0 items-center gap-2">
            <button
              type="button"
              onClick={openByokSettings}
              title="Configure BYOK Live Mode"
              className={`inline-flex shrink-0 items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-medium transition-colors focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong ${
                isLiveMode
                  ? "border-amber-600/25 bg-amber-600/10 text-amber-700 hover:border-amber-600/50 dark:border-amber-500/25 dark:bg-amber-500/10 dark:text-amber-400 dark:hover:border-amber-500/50"
                  : "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 hover:border-emerald-600/50 dark:border-emerald-500/25 dark:bg-emerald-500/10 dark:text-emerald-400 dark:hover:border-emerald-500/50"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isLiveMode ? "bg-amber-500" : "bg-emerald-500"
                }`}
              />
              {isLiveMode ? (
                "LIVE BYOK"
              ) : (
                <>
                  SANDBOX
                  <span className="hidden sm:inline"> · Use Live Key</span>
                </>
              )}
            </button>

            <motion.button
              type="button"
              whileTap={{ scale: 0.96 }}
              onClick={handleNewChat}
              disabled={messages.length === 0 && !input}
              aria-label="Start new chat"
              className="inline-flex h-8 items-center gap-1.5 rounded-md border border-hairline bg-canvas px-2.5 font-mono text-[11px] font-medium text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong disabled:cursor-not-allowed disabled:opacity-40"
            >
              <SquarePen className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">New Chat</span>
            </motion.button>
          </div>

          <div className="flex shrink-0 items-center gap-1.5">
            <motion.button
              type="button"
              whileTap={{ scale: 0.96 }}
              data-tour="connect-sdk"
              onClick={onOpenConnect}
              aria-label="Connect SDK and AI agents"
              className="inline-flex h-8 items-center gap-1.5 rounded-md border border-hairline bg-canvas px-2.5 font-mono text-[11px] font-medium text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
            >
              <Terminal className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Connect SDK</span>
            </motion.button>

            <motion.button
              type="button"
              whileTap={{ scale: 0.96 }}
              onClick={onOpenGuide}
              aria-label="Start interactive walkthrough"
              className="inline-flex h-8 items-center gap-1.5 rounded-md border border-hairline bg-canvas px-2.5 font-mono text-[11px] font-medium text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
            >
              <HelpCircle className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Guide</span>
            </motion.button>

            <motion.button
              type="button"
              whileTap={{ scale: 0.96 }}
              onClick={handleToggleInspector}
              aria-label="Toggle Pipeline X-Ray inspector"
              className={`inline-flex h-8 w-8 items-center justify-center rounded-md border transition-colors focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong ${
                railOpen
                  ? "border-hairline-strong bg-subtle text-ink"
                  : "border-hairline bg-canvas text-ink-muted hover:border-hairline-strong hover:text-ink"
              }`}
              title="Toggle Pipeline X-Ray"
            >
              <PanelRight className="h-3.5 w-3.5" />
            </motion.button>
          </div>
        </header>

        {/* Scrollable Conversation Thread */}
        <div
          ref={scrollContainerRef}
          onScroll={(e) => {
            const el = e.currentTarget;
            shouldAutoScrollRef.current = el.scrollHeight - el.scrollTop - el.clientHeight <= 120;
          }}
          className="flex-1 overflow-y-auto"
        >
          {messages.length === 0 ? (
            <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col items-center justify-center px-4 py-10 sm:px-6">
              <BifrostMark className="h-10 w-10" />
              <h1 className="mt-4 text-center text-lg font-semibold tracking-tight text-ink sm:text-xl">
                Test routing, semantic caching, and compression
              </h1>
              <p className="mt-1.5 max-w-md text-center text-xs text-ink-muted">
                Send multi-turn prompts through the live gateway and inspect every stage in the
                Pipeline X-Ray rail.
              </p>
              {!isLiveMode && (
                <p className="mt-2 max-w-md text-center font-mono text-[11px] text-ink-faint">
                  Zero-spend Sandbox active —{" "}
                  <button
                    type="button"
                    onClick={openByokSettings}
                    className="font-medium text-ink underline decoration-hairline-strong underline-offset-2 transition-colors hover:text-positive hover:decoration-positive focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
                  >
                    use your own OpenAI/Gemini key (RAM-only)
                  </button>{" "}
                  for live responses.
                </p>
              )}

              {/* 2x2 Starter Cards */}
              <div
                data-tour="starter-presets"
                className="mt-7 grid w-full grid-cols-1 gap-2.5 sm:grid-cols-2"
              >
                {STARTER_CARDS.map((card) => (
                  <motion.button
                    key={card.id}
                    type="button"
                    whileTap={{ scale: 0.985 }}
                    onClick={() => void sendMessage(card.prompt, card.profile)}
                    className="group flex flex-col justify-between rounded-xl border border-hairline bg-surface p-3.5 text-left transition-colors hover:border-hairline-strong hover:bg-subtle/60 focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-semibold text-ink">{card.label}</span>
                        <Badge variant={card.badgeTone}>{card.badge}</Badge>
                      </div>
                      <p className="mt-1.5 text-[11px] leading-relaxed text-ink-muted">
                        {card.desc}
                      </p>
                    </div>
                    <div className="mt-3 flex items-center justify-between font-mono text-[10px] text-ink-faint">
                      <span className="truncate pr-2">&ldquo;{card.prompt.slice(0, 42)}…&rdquo;</span>
                      <ArrowRight className="h-3 w-3 shrink-0 transition-transform duration-150 group-hover:translate-x-0.5 group-hover:text-ink" />
                    </div>
                  </motion.button>
                ))}
              </div>

              {/* 1-Click Paraphrase L2 Pill */}
              <motion.button
                type="button"
                whileTap={{ scale: 0.97 }}
                onClick={() =>
                  void sendMessage(PARAPHRASE_PRESET.prompt, PARAPHRASE_PRESET.profile, {
                    singleTurn: true,
                  })
                }
                className="mt-4 inline-flex items-center gap-2 rounded-full border border-emerald-600/25 bg-emerald-600/10 px-3.5 py-1.5 font-mono text-[11px] font-medium text-emerald-700 transition-colors hover:bg-emerald-600/15 focus:outline-none focus-visible:ring-1 focus-visible:ring-emerald-500/60 dark:border-emerald-500/25 dark:bg-emerald-500/10 dark:text-emerald-400"
              >
                <Sparkles className="h-3.5 w-3.5" />
                <span>{PARAPHRASE_PRESET.label}</span>
                <span className="text-ink-faint">·</span>
                <span className="text-[10px] opacity-80">Test semantic cache hit</span>
              </motion.button>
            </div>
          ) : (
            <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-4 py-6 sm:px-6">
              {messages.map((msg) => {
                if (msg.role === "user") {
                  return (
                    <motion.div
                      key={msg.id}
                      initial={{ opacity: 0, y: 6 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
                      className="flex justify-end"
                    >
                      <div className="max-w-[82%] whitespace-pre-wrap break-words rounded-2xl border border-hairline bg-subtle px-4 py-2.5 text-[13.5px] leading-relaxed text-ink">
                        {msg.content}
                      </div>
                    </motion.div>
                  );
                }

                const isSelected = inspectedMessage?.id === msg.id;
                const footerItems = formatInlineFooter(msg);
                const redactions = msg.headers?.redactions ? Number(msg.headers.redactions) : 0;

                return (
                  <motion.article
                    key={msg.id}
                    initial={{ opacity: 0, y: 6 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                    onClick={() => setSelectedId(msg.id)}
                    className={`group flex cursor-pointer gap-3.5 rounded-xl border px-2.5 py-2.5 transition-colors sm:-mx-3 sm:px-3 ${
                      isSelected
                        ? "border-hairline bg-surface/70"
                        : "border-transparent hover:bg-surface/40"
                    }`}
                    title="Click to inspect this turn in Pipeline X-Ray"
                  >
                    <BifrostMark className="mt-0.5 h-6 w-6 shrink-0" />
                    <div className="min-w-0 flex-1">
                      {msg.error ? (
                        <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 font-mono text-xs text-rose-600 dark:text-rose-400">
                          {msg.error}
                        </div>
                      ) : msg.content ? (
                        <div className="whitespace-pre-wrap break-words text-[13.5px] leading-relaxed text-ink">
                          {msg.content}
                          {msg.streaming && (
                            <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse rounded-sm bg-ink align-middle" />
                          )}
                        </div>
                      ) : msg.streaming ? (
                        <div className="flex items-center gap-2 py-1 font-mono text-xs text-ink-muted">
                          <Loader2 className="h-3.5 w-3.5 animate-spin text-ink-faint" />
                          Waiting for first token…
                        </div>
                      ) : (
                        <span className="font-mono text-xs text-ink-faint">
                          {msg.stopped ? "Generation stopped." : "Empty response."}
                        </span>
                      )}

                      {(msg.headers || msg.elapsedMs !== null) && (
                        <div className="mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 font-mono text-[10.5px] text-ink-faint">
                          <div className="flex flex-wrap items-center gap-1.5">
                            {footerItems.map((item, idx) => (
                              <span
                                key={`${msg.id}-ft-${idx}`}
                                className="inline-flex items-center gap-1.5"
                              >
                                {idx > 0 && <span className="opacity-40">·</span>}
                                <span
                                  className={
                                    item.startsWith("L1") ||
                                    item.startsWith("L2") ||
                                    item.startsWith("-$") ||
                                    item.endsWith("tok saved")
                                      ? "text-positive"
                                      : "text-ink-muted"
                                  }
                                >
                                  {item}
                                </span>
                              </span>
                            ))}
                            {msg.headers?.escalated === "true" && (
                              <Badge variant="amber">ESC</Badge>
                            )}
                            {redactions > 0 && (
                              <Badge variant="amber">PII:{redactions}</Badge>
                            )}
                            {msg.stopped && <span className="text-ink-faint">· stopped</span>}
                          </div>

                          {msg.content && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                void handleCopy(msg.id, msg.content);
                              }}
                              className="ml-auto inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-ink-faint opacity-70 transition-opacity hover:bg-subtle hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong group-hover:opacity-100"
                              aria-label="Copy response"
                            >
                              {copiedId === msg.id ? (
                                <>
                                  <Check className="h-3 w-3 text-positive" />
                                  Copied
                                </>
                              ) : (
                                <>
                                  <Copy className="h-3 w-3" />
                                  Copy
                                </>
                              )}
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  </motion.article>
                );
              })}

              {!running && (
                <div className="flex justify-start pl-9">
                  <button
                    type="button"
                    onClick={() =>
                      void sendMessage(PARAPHRASE_PRESET.prompt, PARAPHRASE_PRESET.profile, {
                        singleTurn: true,
                      })
                    }
                    className="inline-flex items-center gap-1.5 rounded-full border border-hairline bg-surface px-2.5 py-1 font-mono text-[10px] text-ink-muted transition-colors hover:border-emerald-500/40 hover:text-positive focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
                  >
                    <Sparkles className="h-3 w-3" />
                    Send Paraphrase L2
                  </button>
                </div>
              )}

              <div ref={threadEndRef} />
            </div>
          )}
        </div>

        {/* Composer-First Docked Bottom Box */}
        <div className="shrink-0 bg-gradient-to-t from-canvas via-canvas to-canvas/85 px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-2 sm:px-6">
          <div className="mx-auto w-full max-w-3xl">
            <div className="rounded-2xl border border-hairline bg-surface shadow-sm transition-all duration-150 focus-within:border-hairline-strong focus-within:ring-1 focus-within:ring-hairline-strong/60">
              <textarea
                ref={textareaRef}
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="Ask anything to test routing, caching, or compression…"
                aria-label="Prompt composer"
                className="max-h-[200px] w-full resize-none bg-transparent px-4 pb-2 pt-3.5 text-[13.5px] leading-relaxed text-ink placeholder:text-ink-faint outline-none"
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    void sendMessage(input);
                  }
                }}
              />

              {/* Sleek Bottom Control Bar */}
              <div
                data-tour="composer-controls"
                className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline/70 px-3 py-2"
              >
                <div className="flex flex-wrap items-center gap-1.5">
                  <Select
                    compact
                    placement="top"
                    value={model}
                    onChange={onModelChange}
                    options={MODEL_OPTIONS}
                    ariaLabel="Select model"
                    className="w-36 sm:w-40"
                    menuClassName="w-72"
                  />

                  <div
                    className="hidden rounded-full border border-hairline bg-canvas p-0.5 sm:flex"
                    role="group"
                    aria-label="Routing profile"
                  >
                    {PROFILES.map((p) => {
                      const active = profile === p;
                      return (
                        <button
                          key={p}
                          type="button"
                          onClick={() => onProfileChange(p)}
                          className={`relative rounded-full px-2 py-0.5 font-mono text-[10.5px] font-medium transition-colors focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong ${
                            active ? "text-action-ink" : "text-ink-muted hover:text-ink"
                          }`}
                        >
                          {active && (
                            <motion.span
                              layoutId="pg-profile-pill"
                              transition={{
                                type: "spring",
                                stiffness: 520,
                                damping: 38,
                                mass: 0.7,
                              }}
                              className="absolute inset-0 rounded-full bg-action"
                            />
                          )}
                          <span className="relative z-10">{p}</span>
                        </button>
                      );
                    })}
                  </div>

                  {/* Upward Settings Popover */}
                  <div ref={settingsRef} className="relative">
                    <motion.button
                      type="button"
                      whileTap={{ scale: 0.95 }}
                      aria-haspopup="dialog"
                      aria-expanded={settingsOpen}
                      aria-label="Pipeline and BYOK settings"
                      onClick={() => setSettingsOpen((v) => !v)}
                      className={`relative inline-flex h-[26px] items-center gap-1.5 rounded-md border px-2 font-mono text-[10.5px] font-medium transition-colors focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong ${
                        settingsOpen
                          ? "border-hairline-strong bg-subtle text-ink"
                          : "border-hairline bg-canvas text-ink-muted hover:border-hairline-strong hover:text-ink"
                      }`}
                    >
                      <SlidersHorizontal className="h-3 w-3" />
                      <span className="sm:hidden">{profile}</span>
                      <span className="hidden md:inline">Settings</span>
                      {hasSettingsDot && (
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${
                            byokActive ? "bg-amber-500" : "bg-ink-muted"
                          }`}
                        />
                      )}
                    </motion.button>

                    <AnimatePresence>
                      {settingsOpen && (
                        <motion.div
                          role="dialog"
                          aria-label="Request settings"
                          initial={{ opacity: 0, y: 6, scale: 0.98 }}
                          animate={{ opacity: 1, y: 0, scale: 1 }}
                          exit={{ opacity: 0, y: 4, scale: 0.98 }}
                          transition={{ duration: 0.14, ease: [0.22, 1, 0.36, 1] }}
                          style={{ transformOrigin: "bottom left" }}
                          className="absolute bottom-full left-0 z-40 mb-2 w-80 max-w-[calc(100vw-2rem)] divide-y divide-hairline overflow-hidden rounded-lg border border-hairline-strong bg-surface shadow-xl shadow-black/25 dark:shadow-black/60"
                        >
                          {/* Profile selector for narrow screens */}
                          <div className="p-3 sm:hidden">
                            <div className="mb-2 font-mono text-[10px] uppercase tracking-wider text-ink-faint">
                              Profile
                            </div>
                            <div className="grid grid-cols-4 gap-1 rounded-md border border-hairline bg-canvas p-0.5">
                              {PROFILES.map((p) => (
                                <button
                                  key={p}
                                  type="button"
                                  onClick={() => onProfileChange(p)}
                                  className={`rounded px-1.5 py-1 font-mono text-[10px] font-medium transition-colors ${
                                    profile === p ? "bg-action text-action-ink" : "text-ink-muted"
                                  }`}
                                >
                                  {p}
                                </button>
                              ))}
                            </div>
                          </div>

                          <div className="space-y-2.5 p-3.5">
                            <div className="font-mono text-[10px] uppercase tracking-wider text-ink-faint">
                              Pipeline Controls
                            </div>
                            <div className="flex flex-col gap-2">
                              <Switch
                                checked={stream}
                                onChange={setStream}
                                label="SSE Stream"
                                accent="emerald"
                              />
                              <Switch
                                checked={cacheBypass}
                                onChange={setCacheBypass}
                                label="Bypass Cache"
                                accent="amber"
                              />
                              <Switch
                                checked={routePin}
                                onChange={setRoutePin}
                                label="Pin Route"
                                accent="ink"
                              />
                            </div>
                          </div>

                          <div className="space-y-2.5 bg-subtle/40 p-3.5">
                            <div className="flex items-center justify-between">
                              <span className="inline-flex items-center gap-1.5 font-mono text-[10px] uppercase tracking-wider text-ink-faint">
                                <Lock className="h-3 w-3" />
                                BYOK Live Mode
                              </span>
                              {byokActive && <Badge variant="amber">ACTIVE</Badge>}
                            </div>
                            <label className="block space-y-1">
                              <span className="font-mono text-[10px] text-ink-muted">
                                X-Provider-Key
                              </span>
                              <input
                                ref={providerKeyInputRef}
                                type="password"
                                autoComplete="off"
                                value={providerKey}
                                onChange={(e) => setProviderKey(e.target.value)}
                                placeholder="sk-..."
                                className="input-field w-full font-mono text-xs"
                              />
                            </label>
                            <label className="block space-y-1">
                              <span className="font-mono text-[10px] text-ink-muted">
                                X-Upstream-URL (optional)
                              </span>
                              <input
                                type="url"
                                autoComplete="off"
                                value={upstreamUrl}
                                onChange={(e) => setUpstreamUrl(e.target.value)}
                                placeholder="https://api.openai.com/v1"
                                className="input-field w-full font-mono text-xs"
                              />
                            </label>
                            <p className="text-[10px] leading-relaxed text-ink-faint">
                              Provider keys stay in browser RAM only (never stored or logged).
                              Virtual keys are SHA-256 hashed. Prompts are PII-redacted before
                              caching or storage.
                            </p>
                          </div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>
                </div>

                <div className="flex items-center gap-2">
                  <span className="metric-num rounded-full border border-hairline bg-canvas px-2 py-0.5 text-[10px] text-ink-muted">
                    ~{estTokens} tok
                  </span>

                  {running ? (
                    <motion.button
                      type="button"
                      whileTap={{ scale: 0.92 }}
                      onClick={handleStop}
                      aria-label="Stop generation"
                      className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-action text-action-ink shadow-sm transition-colors hover:bg-action-hover focus:outline-none focus-visible:ring-2 focus-visible:ring-hairline-strong"
                    >
                      <Square className="h-3 w-3 fill-current" />
                    </motion.button>
                  ) : (
                    <motion.button
                      type="button"
                      whileTap={{ scale: 0.92 }}
                      disabled={!input.trim()}
                      onClick={() => void sendMessage(input)}
                      aria-label="Send message"
                      className="inline-flex h-8 w-8 items-center justify-center rounded-full bg-action text-action-ink shadow-sm transition-all hover:bg-action-hover focus:outline-none focus-visible:ring-2 focus-visible:ring-hairline-strong disabled:cursor-not-allowed disabled:opacity-30"
                    >
                      <ArrowUp className="h-4 w-4" />
                    </motion.button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Desktop Collapsible Right Inspector Rail */}
      <AnimatePresence initial={false}>
        {railOpen && (
          <motion.aside
            data-tour="pipeline-xray"
            initial={{ width: 0, opacity: 0 }}
            animate={{ width: "auto", opacity: 1 }}
            exit={{ width: 0, opacity: 0 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="hidden h-full shrink-0 overflow-hidden border-l border-hairline bg-surface lg:block"
          >
            <div className="flex h-full w-80 flex-col xl:w-96">
              <div className="flex h-12 shrink-0 items-center justify-between border-b border-hairline px-5">
                <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink">
                  Pipeline X-Ray
                </span>
                {running ? (
                  <Badge variant="contrast">
                    <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-400" />
                    LIVE
                  </Badge>
                ) : inspectedMessage?.headers ? (
                  <CacheBadge status={inspectedMessage.headers.cache} />
                ) : (
                  <Badge variant="emerald">ARMED</Badge>
                )}
              </div>

              <div className="flex-1 overflow-y-auto">
                <PipelineXRay {...xRayProps} />
              </div>
            </div>
          </motion.aside>
        )}
      </AnimatePresence>

      {/* Mobile Inspector Drawer (< lg) */}
      <AnimatePresence>
        {mobileRailOpen && (
          <div className="fixed inset-0 z-50 flex justify-end lg:hidden">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.15 }}
              onClick={() => setMobileRailOpen(false)}
              className="absolute inset-0 bg-black/50"
            />
            <motion.aside
              initial={{ x: "100%" }}
              animate={{ x: 0 }}
              exit={{ x: "100%" }}
              transition={{ type: "spring", stiffness: 460, damping: 42 }}
              className="relative flex h-full w-full max-w-sm flex-col border-l border-hairline bg-surface"
            >
              <div className="flex h-12 shrink-0 items-center justify-between border-b border-hairline px-5">
                <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-ink">
                  Pipeline X-Ray
                </span>
                <button
                  type="button"
                  onClick={() => setMobileRailOpen(false)}
                  className="rounded p-1 text-ink-faint hover:bg-subtle hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
                  aria-label="Close Pipeline X-Ray"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="flex-1 overflow-y-auto">
                <PipelineXRay {...xRayProps} />
              </div>
            </motion.aside>
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}
