import { useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  HelpCircle,
  KeyRound,
  LayoutDashboard,
  Moon,
  Search,
  SquarePen,
  Sun,
  Terminal,
  TerminalSquare,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { NavTab } from "./Sidebar";
import { useTheme } from "../lib/theme";

interface CommandItem {
  id: string;
  label: string;
  hint: string;
  group: string;
  icon: typeof LayoutDashboard;
  action: () => void;
}

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (tab: NavTab) => void;
  onOpenConnect: () => void;
  onClearChat: () => void;
  onOpenGuide: () => void;
}

export function CommandPalette({
  open,
  onClose,
  onNavigate,
  onOpenConnect,
  onClearChat,
  onOpenGuide,
}: CommandPaletteProps) {
  const { theme, toggleTheme } = useTheme();
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const items = useMemo<CommandItem[]>(
    () => [
      {
        id: "nav-overview",
        label: "Overview",
        hint: "KPIs, cost savings & router specs",
        group: "Navigate",
        icon: LayoutDashboard,
        action: () => onNavigate("overview"),
      },
      {
        id: "nav-playground",
        label: "Playground",
        hint: "Multi-turn chat & Pipeline X-Ray",
        group: "Navigate",
        icon: TerminalSquare,
        action: () => onNavigate("playground"),
      },
      {
        id: "nav-traces",
        label: "Traces",
        hint: "Latency waterfalls & compression diffs",
        group: "Navigate",
        icon: Activity,
        action: () => onNavigate("traces"),
      },
      {
        id: "nav-keys",
        label: "Virtual Keys",
        hint: "Mint & revoke bf_live_* keys",
        group: "Navigate",
        icon: KeyRound,
        action: () => onNavigate("keys"),
      },
      {
        id: "act-connect",
        label: "Connect SDK / Agents",
        hint: "Python, TypeScript, cURL, LangChain, CrewAI",
        group: "Actions",
        icon: Terminal,
        action: onOpenConnect,
      },
      {
        id: "act-new-chat",
        label: "New Chat / Clear Thread",
        hint: "Reset Playground conversation",
        group: "Actions",
        icon: SquarePen,
        action: onClearChat,
      },
      {
        id: "act-theme",
        label: theme === "dark" ? "Switch to Light Mode" : "Switch to Dark Mode",
        hint: "Toggle console appearance",
        group: "Actions",
        icon: theme === "dark" ? Sun : Moon,
        action: () => toggleTheme(),
      },
      {
        id: "act-guide",
        label: "Replay Walkthrough",
        hint: "5-step interactive product tour",
        group: "Actions",
        icon: HelpCircle,
        action: onOpenGuide,
      },
    ],
    [onNavigate, onOpenConnect, onClearChat, onOpenGuide, theme, toggleTheme]
  );

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) =>
        item.label.toLowerCase().includes(q) ||
        item.hint.toLowerCase().includes(q) ||
        item.group.toLowerCase().includes(q)
    );
  }, [items, query]);

  useEffect(() => {
    if (!open) {
      setQuery("");
      setActiveIdx(0);
      return;
    }
    const timer = window.setTimeout(() => inputRef.current?.focus(), 20);
    return () => window.clearTimeout(timer);
  }, [open]);

  useEffect(() => {
    setActiveIdx(0);
  }, [query]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
      } else if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIdx((i) => (filtered.length ? (i + 1) % filtered.length : 0));
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIdx((i) => (filtered.length ? (i - 1 + filtered.length) % filtered.length : 0));
      } else if (e.key === "Enter" && filtered[activeIdx]) {
        e.preventDefault();
        filtered[activeIdx].action();
        onClose();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, filtered, activeIdx, onClose]);

  return (
    <AnimatePresence>
      {open && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-[14vh]"
          role="dialog"
          aria-modal="true"
          aria-label="Command palette"
        >
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.14 }}
            onClick={onClose}
            className="absolute inset-0 bg-black/55"
          />

          <motion.div
            initial={{ opacity: 0, y: -8, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -6, scale: 0.98 }}
            transition={{ duration: 0.15, ease: [0.22, 1, 0.36, 1] }}
            className="relative z-10 w-full max-w-lg overflow-hidden rounded-xl border border-hairline-strong bg-surface shadow-2xl shadow-black/35"
          >
            <div className="flex items-center gap-2.5 border-b border-hairline px-4 py-3">
              <Search className="h-4 w-4 shrink-0 text-ink-faint" />
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Jump to view or run command…"
                aria-label="Search commands"
                className="w-full bg-transparent text-sm text-ink placeholder:text-ink-faint outline-none"
              />
              <kbd className="kbd-cap shrink-0">ESC</kbd>
            </div>

            <div className="max-h-80 overflow-y-auto p-1.5">
              {filtered.length === 0 ? (
                <div className="px-3 py-8 text-center font-mono text-xs text-ink-faint">
                  No matching commands for &ldquo;{query}&rdquo;
                </div>
              ) : (
                filtered.map((item, idx) => {
                  const Icon = item.icon;
                  const active = idx === activeIdx;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onMouseEnter={() => setActiveIdx(idx)}
                      onClick={() => {
                        item.action();
                        onClose();
                      }}
                      className={`flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left transition-colors focus:outline-none ${
                        active ? "bg-subtle text-ink" : "text-ink-muted hover:bg-subtle/60"
                      }`}
                    >
                      <Icon
                        className={`h-4 w-4 shrink-0 ${
                          active ? "text-ink" : "text-ink-faint"
                        }`}
                      />
                      <div className="min-w-0 flex-1">
                        <div className="text-[13px] font-medium text-ink">{item.label}</div>
                        <div className="truncate font-mono text-[10.5px] text-ink-faint">
                          {item.hint}
                        </div>
                      </div>
                      <span className="shrink-0 font-mono text-[10px] uppercase tracking-wider text-ink-faint">
                        {item.group}
                      </span>
                    </button>
                  );
                })
              )}
            </div>

            <div className="flex items-center justify-between border-t border-hairline bg-canvas/60 px-4 py-2 font-mono text-[10px] text-ink-faint">
              <span className="inline-flex items-center gap-1.5">
                <kbd className="kbd-cap">↑</kbd>
                <kbd className="kbd-cap">↓</kbd>
                navigate
              </span>
              <span className="inline-flex items-center gap-1.5">
                <kbd className="kbd-cap">↵</kbd>
                select
              </span>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}
