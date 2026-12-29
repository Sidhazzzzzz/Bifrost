### frontend/.env.example
```example
# Base URL of the Bifrost v2 FastAPI gateway (no trailing slash).
# Local dev: http://localhost:8000
# Production (Cloudflare Pages): https://bifrost-gateway.onrender.com
VITE_API_BASE_URL=http://localhost:8000

```

### frontend/.gitkeep
```gitkeep

```

### frontend/index.html
```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Bifrost — LLM Routing &amp; Caching Gateway</title>
    <meta
      name="description"
      content="Engineering observability console for Bifrost v2: OpenAI-compatible LLM routing, semantic caching, token compression, and trace inspection."
    />
    <link
      rel="icon"
      type="image/svg+xml"
      href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%2309090b'/%3E%3Cpath d='M8 9h9a4.5 4.5 0 0 1 0 9H8V9zm0 9h10.5a4.5 4.5 0 0 1 0 9H8v-9z' fill='none' stroke='%23fafafa' stroke-width='2.25' stroke-linejoin='round'/%3E%3Ccircle cx='24.5' cy='9' r='2' fill='%2310b981'/%3E%3C/svg%3E"
    />
    <link rel="preconnect" href="https://fonts.googleapis.com" />
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
    <link
      href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap"
      rel="stylesheet"
    />
    <script>
      (function () {
        try {
          var stored = localStorage.getItem("bifrost-theme");
          var prefersDark =
            window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
          var isDark = stored === "dark" || (stored !== "light" && prefersDark);
          if (stored === "light") isDark = false;
          document.documentElement.classList.toggle("dark", isDark);
          document.documentElement.style.colorScheme = isDark ? "dark" : "light";
        } catch (e) {
          document.documentElement.classList.add("dark");
        }
      })();
    </script>
  </head>
  <body class="bg-canvas text-ink antialiased selection:bg-action selection:text-action-ink">
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>

```

### frontend/package.json
```json
{
  "name": "bifrost-dashboard",
  "private": true,
  "version": "2.0.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "preview": "vite preview"
  },
  "dependencies": {
    "lucide-react": "^0.475.0",
    "motion": "^15.0.3",
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "recharts": "^2.15.1"
  },
  "devDependencies": {
    "@types/react": "^18.3.18",
    "@types/react-dom": "^18.3.5",
    "@vitejs/plugin-react": "^4.3.4",
    "autoprefixer": "^10.4.20",
    "postcss": "^8.4.49",
    "tailwindcss": "^3.4.17",
    "typescript": "^5.7.3",
    "vite": "^6.1.0"
  }
}

```

### frontend/postcss.config.js
```js
export default {
  plugins: {
    tailwindcss: {},
    autoprefixer: {},
  },
};

```

### frontend/public/_headers
```
/*
  X-Frame-Options: DENY
  X-Content-Type-Options: nosniff
  Referrer-Policy: strict-origin-when-cross-origin
  Permissions-Policy: camera=(), microphone=(), geolocation=()

```

### frontend/src/App.tsx
```tsx
import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Menu } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { getSystemStatus, type BifrostProfile, type SystemStatus } from "./lib/api";
import { useWorkspace } from "./lib/workspace";
import { BifrostMark, MobileDrawer, Sidebar, type NavTab } from "./components/Sidebar";
import { ThemeToggle } from "./components/ThemeToggle";
import { ConnectModal } from "./components/ConnectModal";
import { WorkspaceModal } from "./components/WorkspaceModal";
import { CommandPalette } from "./components/CommandPalette";
import { Walkthrough, type WalkthroughMode } from "./components/Walkthrough";
import { NotFoundPage } from "./pages/NotFoundPage";

const OverviewPage = lazy(() =>
  import("./pages/OverviewPage").then((m) => ({ default: m.OverviewPage }))
);
const PlaygroundPage = lazy(() =>
  import("./pages/PlaygroundPage").then((m) => ({ default: m.PlaygroundPage }))
);
const TracesPage = lazy(() =>
  import("./pages/TracesPage").then((m) => ({ default: m.TracesPage }))
);
const KeysPage = lazy(() =>
  import("./pages/KeysPage").then((m) => ({ default: m.KeysPage }))
);

const VALID_TABS: NavTab[] = ["overview", "playground", "traces", "keys"];

const PAGE_TITLES: Record<NavTab, string> = {
  overview: "Overview — Bifrost",
  playground: "Playground — Bifrost",
  traces: "Traces — Bifrost",
  keys: "Virtual Keys — Bifrost",
};

type RouteState = { tab: NavTab | null; raw: string };

function parseHash(): RouteState {
  const raw = window.location.hash.replace(/^#\/?/, "").trim();
  if (!raw) return { tab: "overview", raw: "overview" };
  if (VALID_TABS.includes(raw as NavTab)) {
    return { tab: raw as NavTab, raw };
  }
  return { tab: null, raw };
}

function PageFallback() {
  return (
    <div className="flex min-h-[40vh] items-center justify-center px-6 py-12 font-mono text-xs text-ink-faint">
      Loading view…
    </div>
  );
}

export function App() {
  const { workspace } = useWorkspace();
  const [route, setRoute] = useState<RouteState>(parseHash);
  const [mobileMenuOpen, setMobileMenuOpen] = useState<boolean>(false);
  const [connectOpen, setConnectOpen] = useState<boolean>(false);
  const [workspaceOpen, setWorkspaceOpen] = useState<boolean>(false);
  const [commandOpen, setCommandOpen] = useState<boolean>(false);
  const [guideOpen, setGuideOpen] = useState<boolean>(false);
  const [guideMode, setGuideMode] = useState<WalkthroughMode>("tab");
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  // Shared Playground controls so ConnectModal always reflects active selection
  const [model, setModel] = useState<string>("gpt-4o");
  const [profile, setProfile] = useState<BifrostProfile>("balanced");
  const [resetSignal, setResetSignal] = useState<number>(0);

  const pollStatus = useCallback(async () => {
    try {
      const s = await getSystemStatus();
      setStatus(s);
      setStatusError(null);
    } catch (err) {
      setStatusError(err instanceof Error ? err.message : "Unreachable");
    }
  }, []);

  useEffect(() => {
    void pollStatus();
    const id = window.setInterval(() => {
      void pollStatus();
    }, 15_000);
    return () => window.clearInterval(id);
  }, [pollStatus, workspace.tenantId]);

  useEffect(() => {
    const onRouteChange = () => setRoute(parseHash());
    window.addEventListener("hashchange", onRouteChange);
    window.addEventListener("popstate", onRouteChange);
    return () => {
      window.removeEventListener("hashchange", onRouteChange);
      window.removeEventListener("popstate", onRouteChange);
    };
  }, []);

  useEffect(() => {
    document.title = route.tab ? PAGE_TITLES[route.tab] : "Not Found — Bifrost";
  }, [route.tab]);

  // Global Ctrl+K / Cmd+K shortcut for Command Palette
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandOpen((v) => !v);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  // Auto-offer walkthrough once on first visit
  useEffect(() => {
    try {
      if (!window.localStorage.getItem("bifrost_tour_seen")) {
        const timer = window.setTimeout(() => {
          setGuideMode("full");
          setGuideOpen(true);
        }, 600);
        return () => window.clearTimeout(timer);
      }
    } catch {
      // Ignore storage errors
    }
  }, []);

  const openTabGuide = useCallback(() => {
    setGuideMode("tab");
    setGuideOpen(true);
  }, []);

  const handleSelect = useCallback((tab: NavTab) => {
    setRoute({ tab, raw: tab });
    if (window.location.hash !== `#${tab}`) {
      window.history.pushState(null, "", `#${tab}`);
    }
  }, []);

  const handleEnsurePlayground = useCallback(() => {
    setRoute((prev) => {
      if (prev.tab === "playground") return prev;
      if (window.location.hash !== "#playground") {
        window.history.pushState(null, "", "#playground");
      }
      return { tab: "playground", raw: "playground" };
    });
  }, []);

  const handleClearChat = useCallback(() => {
    setResetSignal((n) => n + 1);
    handleSelect("playground");
  }, [handleSelect]);

  const viewKey = route.tab ?? `404-${route.raw}`;

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      <Sidebar
        activeTab={route.tab}
        onSelect={handleSelect}
        status={status}
        statusError={statusError}
        onOpenConnect={() => setConnectOpen(true)}
        onOpenGuide={openTabGuide}
        onOpenWorkspace={() => setWorkspaceOpen(true)}
        onOpenCommand={() => setCommandOpen(true)}
      />
      <MobileDrawer
        open={mobileMenuOpen}
        onClose={() => setMobileMenuOpen(false)}
        activeTab={route.tab}
        onSelect={handleSelect}
        status={status}
        statusError={statusError}
        onOpenConnect={() => setConnectOpen(true)}
        onOpenGuide={openTabGuide}
        onOpenWorkspace={() => setWorkspaceOpen(true)}
        onOpenCommand={() => setCommandOpen(true)}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        {/* Responsive mobile top bar */}
        <header className="sticky top-0 z-30 flex h-12 items-center justify-between border-b border-hairline bg-surface px-4 lg:hidden">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="-ml-1 rounded-md p-1.5 text-ink-muted transition-colors hover:bg-subtle hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
              aria-label="Open navigation menu"
            >
              <Menu className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => handleSelect("overview")}
              className="flex items-center gap-2 rounded focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
            >
              <BifrostMark className="h-5 w-5" />
              <span className="text-sm font-semibold tracking-tight text-ink">Bifrost</span>
            </button>
          </div>
          <div className="flex items-center gap-2">
            {status && (
              <span
                className={`inline-flex items-center gap-1 font-mono text-[10px] font-medium ${
                  status.sandbox_mode
                    ? "text-emerald-600 dark:text-emerald-400"
                    : "text-amber-600 dark:text-amber-400"
                }`}
              >
                <span className="relative flex h-1.5 w-1.5">
                  <span
                    className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-60 ${
                      status.sandbox_mode ? "bg-emerald-500" : "bg-amber-500"
                    }`}
                  />
                  <span
                    className={`relative inline-flex h-1.5 w-1.5 rounded-full ${
                      status.sandbox_mode ? "bg-emerald-500" : "bg-amber-500"
                    }`}
                  />
                </span>
                {status.sandbox_mode ? "SANDBOX" : "LIVE"}
              </span>
            )}
            <ThemeToggle compact />
          </div>
        </header>

        <main className="min-w-0 flex-1">
          {/* Keep Playground mounted across tab switches so thread, SSE stream, and BYOK key survive */}
          <div className={route.tab === "playground" ? "block min-w-0" : "hidden"}>
            <Suspense fallback={<PageFallback />}>
              <PlaygroundPage
                key={`playground-${workspace.tenantId}`}
                isActive={route.tab === "playground"}
                model={model}
                onModelChange={setModel}
                profile={profile}
                onProfileChange={setProfile}
                onOpenConnect={() => setConnectOpen(true)}
                onOpenGuide={openTabGuide}
                resetSignal={resetSignal}
                sandboxMode={status?.sandbox_mode ?? true}
              />
            </Suspense>
          </div>

          {route.tab !== "playground" && (
            <AnimatePresence mode="wait" initial={false}>
              <motion.div
                key={viewKey}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.15, ease: [0.22, 1, 0.36, 1] }}
                className="min-w-0"
              >
                <Suspense fallback={<PageFallback />}>
                  {route.tab === "overview" && (
                    <OverviewPage
                      key={`overview-${workspace.tenantId}`}
                      status={status}
                      onOpenPlayground={() => handleSelect("playground")}
                      onOpenGuide={openTabGuide}
                    />
                  )}
                  {route.tab === "traces" && (
                    <TracesPage
                      key={`traces-${workspace.tenantId}`}
                      onOpenGuide={openTabGuide}
                    />
                  )}
                  {route.tab === "keys" && (
                    <KeysPage
                      key={`keys-${workspace.tenantId}`}
                      onOpenGuide={openTabGuide}
                    />
                  )}
                  {route.tab === null && (
                    <NotFoundPage route={route.raw} onGoHome={() => handleSelect("overview")} />
                  )}
                </Suspense>
              </motion.div>
            </AnimatePresence>
          )}
        </main>
      </div>

      <ConnectModal
        open={connectOpen}
        onClose={() => setConnectOpen(false)}
        model={model}
        profile={profile}
        onNavigateKeys={() => handleSelect("keys")}
      />

      <WorkspaceModal open={workspaceOpen} onClose={() => setWorkspaceOpen(false)} />

      <CommandPalette
        open={commandOpen}
        onClose={() => setCommandOpen(false)}
        onNavigate={handleSelect}
        onOpenConnect={() => setConnectOpen(true)}
        onClearChat={handleClearChat}
        onOpenGuide={openTabGuide}
      />

      <Walkthrough
        open={guideOpen}
        activeTab={route.tab ?? "overview"}
        mode={guideMode}
        onModeChange={setGuideMode}
        onClose={() => setGuideOpen(false)}
        onEnsurePlayground={handleEnsurePlayground}
      />
    </div>
  );
}

export default App;

```

### frontend/src/components/Badge.tsx
```tsx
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

```

### frontend/src/components/CommandPalette.tsx
```tsx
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

```

### frontend/src/components/ConnectModal.tsx
```tsx
import { useEffect, useMemo, useState } from "react";
import { ArrowUpRight, Check, Copy, KeyRound, Terminal, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { API_BASE_URL, type BifrostProfile } from "../lib/api";
import { useToast } from "./Toast";

type SdkTab = "python" | "typescript" | "curl" | "agentic";

interface ConnectModalProps {
  open: boolean;
  onClose: () => void;
  model: string;
  profile: BifrostProfile;
  onNavigateKeys: () => void;
}

const TABS: Array<{ id: SdkTab; label: string }> = [
  { id: "python", label: "Python (OpenAI SDK)" },
  { id: "typescript", label: "TypeScript" },
  { id: "curl", label: "cURL" },
  { id: "agentic", label: "Agentic (LangChain / CrewAI)" },
];

function buildSnippets(model: string, profile: BifrostProfile): Record<SdkTab, string> {
  const baseUrl = `${API_BASE_URL}/v1`;
  return {
    python: `from openai import OpenAI

client = OpenAI(
    base_url="${baseUrl}",
    api_key="bf_live_YOUR_VIRTUAL_KEY",
    default_headers={"X-Bifrost-Profile": "${profile}"},
)

stream = client.chat.completions.create(
    model="${model}",
    messages=[{"role": "user", "content": "Explain Raft consensus concisely."}],
    stream=True,
)

for chunk in stream:
    print(chunk.choices[0].delta.content or "", end="", flush=True)`,
    typescript: `import OpenAI from "openai";

const client = new OpenAI({
  baseURL: "${baseUrl}",
  apiKey: "bf_live_YOUR_VIRTUAL_KEY",
  defaultHeaders: { "X-Bifrost-Profile": "${profile}" },
});

const completion = await client.chat.completions.create({
  model: "${model}",
  messages: [{ role: "user", content: "Explain Raft consensus concisely." }],
});

console.log(completion.choices[0].message.content);`,
    curl: `curl -N ${baseUrl}/chat/completions \\
  -H "Authorization: Bearer bf_live_YOUR_VIRTUAL_KEY" \\
  -H "X-Bifrost-Profile: ${profile}" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "${model}",
    "stream": true,
    "messages": [{"role": "user", "content": "Explain Raft consensus concisely."}]
  }'`,
    agentic: `# LangChain
from langchain_openai import ChatOpenAI

llm = ChatOpenAI(
    base_url="${baseUrl}",
    api_key="bf_live_YOUR_VIRTUAL_KEY",
    model="${model}",
    default_headers={"X-Bifrost-Profile": "${profile}"},
)

# CrewAI (OpenAI-compatible LLM)
from crewai import LLM

crew_llm = LLM(
    model="openai/${model}",
    base_url="${baseUrl}",
    api_key="bf_live_YOUR_VIRTUAL_KEY",
    extra_headers={"X-Bifrost-Profile": "${profile}"},
)`,
  };
}

export function ConnectModal({
  open,
  onClose,
  model,
  profile,
  onNavigateKeys,
}: ConnectModalProps) {
  const { toast } = useToast();
  const [tab, setTab] = useState<SdkTab>("python");
  const [copied, setCopied] = useState(false);

  const snippets = useMemo(() => buildSnippets(model, profile), [model, profile]);
  const code = snippets[tab];

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      toast("Snippet copied to clipboard", "success");
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      toast("Clipboard copy failed", "error");
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Connect SDK and AI Agents"
        >
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.15 }}
            onClick={onClose}
            className="absolute inset-0 bg-black/55"
          />

          <motion.div
            initial={{ opacity: 0, y: 12, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 8, scale: 0.98 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="relative z-10 w-full max-w-2xl overflow-hidden rounded-xl border border-hairline-strong bg-surface shadow-2xl shadow-black/30"
          >
            {/* Header */}
            <div className="flex items-start justify-between gap-3 border-b border-hairline px-5 py-4">
              <div className="flex items-center gap-2.5">
                <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-hairline bg-subtle text-ink">
                  <Terminal className="h-4 w-4" />
                </span>
                <div>
                  <h2 className="text-sm font-semibold tracking-tight text-ink">
                    Connect SDK &amp; Agentic Frameworks
                  </h2>
                  <p className="mt-0.5 font-mono text-[11px] text-ink-faint">
                    Base URL: <span className="text-ink-muted">{API_BASE_URL}/v1</span> · model{" "}
                    <span className="text-ink-muted">{model}</span> · profile{" "}
                    <span className="text-ink-muted">{profile}</span>
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close Connect SDK modal"
                className="rounded-md p-1.5 text-ink-faint transition-colors hover:bg-subtle hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* Tabs */}
            <div className="overflow-x-auto border-b border-hairline bg-canvas/50 px-5 pt-2">
              <div className="flex w-max items-center gap-1" role="tablist" aria-label="SDK language">
                {TABS.map(({ id, label }) => {
                  const active = tab === id;
                  return (
                    <button
                      key={id}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      onClick={() => {
                        setTab(id);
                        setCopied(false);
                      }}
                      className={`relative whitespace-nowrap px-3 py-2 font-mono text-[11px] font-medium transition-colors focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong ${
                        active ? "text-ink" : "text-ink-muted hover:text-ink"
                      }`}
                    >
                      {label}
                      {active && (
                        <motion.span
                          layoutId="connect-tab-underline"
                          transition={{ type: "spring", stiffness: 520, damping: 40 }}
                          className="absolute inset-x-0 bottom-0 h-[2px] bg-action"
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* Code Block */}
            <div className="relative p-5">
              <button
                type="button"
                onClick={() => void handleCopy()}
                aria-label="Copy code snippet"
                className="absolute right-7 top-7 inline-flex items-center gap-1 rounded-md border border-hairline bg-surface px-2.5 py-1 font-mono text-[10.5px] font-medium text-ink-muted shadow-sm transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
              >
                {copied ? (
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

              <pre className="max-h-[50vh] overflow-auto rounded-lg border border-hairline bg-canvas p-4 pr-20 font-mono text-[12px] leading-relaxed text-ink">
                <code>{code}</code>
              </pre>

              <div className="mt-4 flex flex-col gap-3 rounded-lg border border-hairline bg-subtle/40 px-3.5 py-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-start gap-2 text-[11.5px] text-ink-muted">
                  <KeyRound className="mt-0.5 h-3.5 w-3.5 shrink-0 text-ink-faint" />
                  <span>
                    Replace <code className="font-mono text-ink">bf_live_YOUR_VIRTUAL_KEY</code> with
                    a scoped key (optional in Sandbox mode).
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onNavigateKeys();
                  }}
                  className="btn-primary inline-flex shrink-0 items-center justify-center gap-1.5 text-xs"
                >
                  Mint Virtual Key
                  <ArrowUpRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}

```

### frontend/src/components/ErrorBoundary.tsx
```tsx
import { Component, type ErrorInfo, type ReactNode } from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
  errorMessage: string;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = {
    hasError: false,
    errorMessage: "",
  };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      errorMessage: error.message || "Unexpected rendering error.",
    };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Bifrost UI error boundary caught:", error, info);
  }

  private handleReset = () => {
    this.setState({ hasError: false, errorMessage: "" });
    if (window.location.hash && window.location.hash !== "#overview") {
      window.location.hash = "#overview";
    }
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    return (
      <div className="flex min-h-screen items-center justify-center bg-canvas px-4 text-ink">
        <div className="w-full max-w-md rounded-xl border border-hairline bg-surface p-6 shadow-sm">
          <div className="flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-rose-500/25 bg-rose-500/10 text-rose-600 dark:text-rose-400">
              <AlertTriangle className="h-4 w-4" />
            </span>
            <div>
              <h1 className="text-sm font-semibold tracking-tight text-ink">
                Dashboard encountered an error
              </h1>
              <p className="font-mono text-[11px] text-ink-faint">
                Render tree halted safely
              </p>
            </div>
          </div>

          <div className="mt-4 overflow-x-auto rounded-md border border-hairline bg-canvas px-3 py-2 font-mono text-[11px] leading-relaxed text-ink-muted">
            {this.state.errorMessage}
          </div>

          <div className="mt-5 flex items-center gap-2">
            <button
              type="button"
              onClick={this.handleReset}
              className="btn-primary inline-flex items-center gap-1.5"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset Dashboard
            </button>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="btn-secondary"
            >
              Reload Page
            </button>
          </div>
        </div>
      </div>
    );
  }
}

```

### frontend/src/components/PipelineXRay.tsx
```tsx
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

```

### frontend/src/components/Sidebar.tsx
```tsx
import {
  Activity,
  HelpCircle,
  KeyRound,
  LayoutDashboard,
  Lock,
  Plus,
  Search,
  Terminal,
  TerminalSquare,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { SystemStatus } from "../lib/api";
import { useWorkspace } from "../lib/workspace";
import { ThemeToggle } from "./ThemeToggle";

export type NavTab = "overview" | "playground" | "traces" | "keys";

interface SidebarProps {
  activeTab: NavTab | null;
  onSelect: (tab: NavTab) => void;
  status: SystemStatus | null;
  statusError: string | null;
  onOpenConnect: () => void;
  onOpenGuide: () => void;
  onOpenWorkspace: () => void;
  onOpenCommand: () => void;
}

interface MobileDrawerProps extends SidebarProps {
  open: boolean;
  onClose: () => void;
}

const NAV_ITEMS: Array<{ id: NavTab; label: string; icon: typeof LayoutDashboard }> = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "playground", label: "Playground", icon: TerminalSquare },
  { id: "traces", label: "Traces", icon: Activity },
  { id: "keys", label: "Virtual Keys", icon: KeyRound },
];

export function BifrostMark({ className = "h-5 w-5" }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" fill="none" className={className} aria-hidden="true">
      <rect width="32" height="32" rx="6" className="fill-action" />
      <path
        d="M8.5 9.5h8.25a4.25 4.25 0 0 1 0 8.5H8.5v-8.5Zm0 8.5h9.5a4.25 4.25 0 0 1 0 8.5H8.5V18Z"
        className="stroke-action-ink"
        strokeWidth="2.2"
        strokeLinejoin="round"
      />
      <circle cx="24" cy="9.5" r="2" className="fill-positive" />
    </svg>
  );
}

function SidebarContent({
  activeTab,
  onSelect,
  status,
  statusError,
  onOpenConnect,
  onOpenGuide,
  onOpenWorkspace,
  onOpenCommand,
  scope,
  onClose,
}: SidebarProps & { scope: "desktop" | "mobile"; onClose?: () => void }) {
  const { workspace, isPrivate } = useWorkspace();
  const breakers = status ? Object.entries(status.circuit_breakers) : [];
  const openBreakers = breakers.filter(([, b]) => b.state === "open").length;
  const halfOpenBreakers = breakers.filter(([, b]) => b.state === "half_open").length;

  const breakerLabel =
    openBreakers > 0
      ? `${openBreakers} open`
      : halfOpenBreakers > 0
        ? `${halfOpenBreakers} probing`
        : "All closed";

  const breakerClass =
    openBreakers > 0
      ? "text-rose-600 dark:text-rose-400"
      : halfOpenBreakers > 0
        ? "text-amber-600 dark:text-amber-400"
        : "text-emerald-600 dark:text-emerald-400";

  return (
    <div className="flex h-full flex-col bg-surface">
      <div className="flex h-12 shrink-0 items-center justify-between border-b border-hairline px-3.5">
        <button
          type="button"
          onClick={() => {
            onSelect("overview");
            onClose?.();
          }}
          className="flex items-center gap-2 rounded-sm text-left transition-opacity hover:opacity-85 focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
        >
          <BifrostMark className="h-6 w-6 shrink-0" />
          <div className="flex items-baseline gap-1.5">
            <span className="text-sm font-semibold tracking-tight text-ink">Bifrost</span>
            <span className="font-mono text-[10px] text-ink-faint">v2</span>
          </div>
        </button>

        {onClose && (
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-ink-faint transition-colors hover:bg-subtle hover:text-ink"
            aria-label="Close navigation menu"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>

      <nav className="flex-1 space-y-0.5 px-2.5 py-3" aria-label="Primary navigation">
        <button
          type="button"
          onClick={() => {
            onOpenCommand();
            onClose?.();
          }}
          aria-label="Open command palette"
          className="mb-3 flex w-full items-center justify-between rounded-md border border-hairline bg-canvas px-2.5 py-1.5 font-mono text-[11px] text-ink-faint transition-colors hover:border-hairline-strong hover:text-ink-muted focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
        >
          <span className="inline-flex items-center gap-1.5">
            <Search className="h-3 w-3" />
            Search…
          </span>
          <kbd className="kbd-cap text-[9.5px]">⌘K</kbd>
        </button>

        <div className="px-2.5 pb-1.5 font-mono text-[10px] uppercase tracking-wider text-ink-faint">
          Console
        </div>
        {NAV_ITEMS.map(({ id, label, icon: Icon }) => {
          const active = activeTab === id;
          return (
            <motion.button
              key={id}
              type="button"
              data-tour={id === "traces" ? "nav-traces" : undefined}
              whileTap={{ scale: 0.985 }}
              onClick={() => {
                onSelect(id);
                onClose?.();
              }}
              aria-current={active ? "page" : undefined}
              className={`group relative flex w-full items-center gap-2.5 rounded-md px-3 py-1.5 text-left text-[13px] font-medium transition-colors duration-150 focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong ${
                active ? "text-ink" : "text-ink-muted hover:text-ink"
              }`}
            >
              {active && (
                <>
                  <motion.span
                    layoutId={`nav-active-bg-${scope}`}
                    transition={{ type: "spring", stiffness: 520, damping: 42, mass: 0.7 }}
                    className="absolute inset-0 rounded-md bg-subtle"
                  />
                  <motion.div
                    layoutId={`nav-active-bar-${scope}`}
                    transition={{ type: "spring", stiffness: 540, damping: 40, mass: 0.65 }}
                    className="absolute bottom-1.5 left-0 top-1.5 w-[2px] rounded-full bg-action"
                  />
                </>
              )}
              <Icon
                className={`relative z-10 h-3.5 w-3.5 shrink-0 transition-colors duration-150 ${
                  active ? "text-ink" : "text-ink-faint group-hover:text-ink-muted"
                }`}
              />
              <span className="relative z-10">{label}</span>
            </motion.button>
          );
        })}
      </nav>

      {/* Compact Scannable Telemetry Block */}
      <div className="space-y-2 border-t border-hairline px-3 py-3">
        {/* Workspace Switcher */}
        <button
          type="button"
          onClick={() => {
            onOpenWorkspace();
            onClose?.();
          }}
          aria-label="Switch or create private workspace"
          className="flex w-full items-center justify-between gap-2 rounded-md border border-hairline bg-canvas px-2.5 py-1.5 text-left transition-colors hover:border-hairline-strong focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
        >
          <span className="flex min-w-0 items-center gap-1.5">
            {isPrivate ? (
              <Lock className="h-3 w-3 shrink-0 text-positive" />
            ) : (
              <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" />
            )}
            <span className="truncate font-mono text-[10.5px] font-medium text-ink">
              {workspace.name}
            </span>
          </span>
          <Plus className="h-3 w-3 shrink-0 text-ink-faint" />
        </button>

        <div className="grid grid-cols-2 gap-1.5">
          <motion.button
            type="button"
            whileTap={{ scale: 0.98 }}
            onClick={() => {
              onOpenConnect();
              onClose?.();
            }}
            aria-label="Open Connect SDK modal"
            title="Connect SDK"
            className="flex items-center justify-center gap-1 whitespace-nowrap rounded-md border border-hairline bg-canvas px-2 py-1.5 font-mono text-[10.5px] font-medium text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
          >
            <Terminal className="h-3 w-3 shrink-0" />
            Connect
          </motion.button>
          <motion.button
            type="button"
            whileTap={{ scale: 0.98 }}
            onClick={() => {
              onOpenGuide();
              onClose?.();
            }}
            aria-label="Open tab guide"
            title="Open Guide"
            className="flex items-center justify-center gap-1 whitespace-nowrap rounded-md border border-hairline bg-canvas px-2 py-1.5 font-mono text-[10.5px] font-medium text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
          >
            <HelpCircle className="h-3 w-3 shrink-0" />
            Guide
          </motion.button>
        </div>

        <div className="rounded-md border border-hairline bg-canvas px-2.5 py-2">
          <div className="mb-2 flex items-center justify-between border-b border-hairline pb-1.5">
            <span className="font-mono text-[10px] font-medium uppercase tracking-wider text-ink-faint">
              Gateway
            </span>
            {statusError ? (
              <span className="inline-flex items-center gap-1.5 font-mono text-[10px] font-medium text-rose-600 dark:text-rose-400">
                <span className="h-1.5 w-1.5 rounded-full bg-rose-500" />
                OFFLINE
              </span>
            ) : status ? (
              <span
                className={`inline-flex items-center gap-1.5 font-mono text-[10px] font-medium ${
                  status.sandbox_mode
                    ? "text-emerald-600 dark:text-emerald-400"
                    : "text-amber-600 dark:text-amber-400"
                }`}
              >
                <span className="relative flex h-1.5 w-1.5">
                  <span
                    className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-60 ${
                      status.sandbox_mode ? "bg-emerald-500" : "bg-amber-500"
                    }`}
                  />
                  <span
                    className={`relative inline-flex h-1.5 w-1.5 rounded-full ${
                      status.sandbox_mode ? "bg-emerald-500" : "bg-amber-500"
                    }`}
                  />
                </span>
                {status.sandbox_mode ? "SANDBOX" : "LIVE"}
              </span>
            ) : (
              <span className="font-mono text-[10px] text-ink-faint">POLLING</span>
            )}
          </div>

          {statusError ? (
            <p className="font-mono text-[10px] leading-snug text-rose-600 dark:text-rose-400">
              {statusError}
            </p>
          ) : status ? (
            <dl className="grid grid-cols-2 gap-x-2 gap-y-1.5 font-mono text-[10px]">
              <div>
                <dt className="text-ink-faint">Router</dt>
                <dd
                  className={
                    status.router_ready
                      ? "font-medium text-emerald-600 dark:text-emerald-400"
                      : "font-medium text-amber-600 dark:text-amber-400"
                  }
                >
                  {status.router_ready ? "ONNX ready" : "Fallback"}
                </dd>
              </div>
              <div>
                <dt className="text-ink-faint">Breakers</dt>
                <dd className={`font-medium ${breakerClass}`}>{breakerLabel}</dd>
              </div>
              <div>
                <dt className="text-ink-faint">Embedder</dt>
                <dd className="truncate text-ink">{status.embedder_mode}</dd>
              </div>
              <div>
                <dt className="text-ink-faint">L2 Cache</dt>
                <dd className="tabular-nums text-ink">{status.cache_entries_in_memory} entries</dd>
              </div>
            </dl>
          ) : (
            <p className="font-mono text-[10px] text-ink-faint">Connecting…</p>
          )}
        </div>

        <ThemeToggle layoutId={`theme-pill-${scope}`} />
      </div>
    </div>
  );
}

export function Sidebar(props: SidebarProps) {
  return (
    <aside className="sticky top-0 hidden h-screen w-56 shrink-0 border-r border-hairline lg:block">
      <SidebarContent {...props} scope="desktop" />
    </aside>
  );
}

export function MobileDrawer({ open, onClose, ...props }: MobileDrawerProps) {
  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 lg:hidden">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.16 }}
            onClick={onClose}
            className="absolute inset-0 bg-black/50"
          />
          <motion.aside
            initial={{ x: "-100%" }}
            animate={{ x: 0 }}
            exit={{ x: "-100%" }}
            transition={{ type: "spring", stiffness: 460, damping: 40 }}
            className="absolute inset-y-0 left-0 w-64 max-w-[82vw] border-r border-hairline bg-surface"
          >
            <SidebarContent {...props} scope="mobile" onClose={onClose} />
          </motion.aside>
        </div>
      )}
    </AnimatePresence>
  );
}

```

### frontend/src/components/ThemeToggle.tsx
```tsx
import type { MouseEvent } from "react";
import { Moon, Sun } from "lucide-react";
import { motion } from "motion/react";
import { useTheme, type Theme } from "../lib/theme";

interface ThemeToggleProps {
  compact?: boolean;
  layoutId?: string;
}

const OPTIONS: Array<{ id: Theme; label: string; Icon: typeof Moon }> = [
  { id: "dark", label: "Dark", Icon: Moon },
  { id: "light", label: "Light", Icon: Sun },
];

export function ThemeToggle({ compact = false, layoutId = "theme-pill" }: ThemeToggleProps) {
  const { theme, toggleTheme } = useTheme();
  const isDark = theme === "dark";

  if (compact) {
    return (
      <motion.button
        type="button"
        whileTap={{ scale: 0.94 }}
        onClick={(e) => toggleTheme(e)}
        className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-hairline bg-surface text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink"
        aria-label={`Switch to ${isDark ? "light" : "dark"} theme`}
        title={`Switch to ${isDark ? "light" : "dark"} theme`}
      >
        {isDark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
      </motion.button>
    );
  }

  const handleSelect = (target: Theme, event: MouseEvent<HTMLButtonElement>) => {
    if (target === theme) return;
    toggleTheme(event);
  };

  return (
    <div
      role="group"
      aria-label="Color theme"
      className="grid grid-cols-2 rounded-full border border-hairline bg-canvas p-0.5"
    >
      {OPTIONS.map(({ id, label, Icon }) => {
        const active = theme === id;
        return (
          <button
            key={id}
            type="button"
            aria-pressed={active}
            onClick={(e) => handleSelect(id, e)}
            className={`relative inline-flex items-center justify-center gap-1.5 rounded-full px-2 py-1 font-mono text-[11px] font-medium transition-colors ${
              active ? "text-ink" : "text-ink-faint hover:text-ink-muted"
            }`}
          >
            {active && (
              <motion.span
                layoutId={layoutId}
                transition={{ type: "spring", stiffness: 520, damping: 38, mass: 0.7 }}
                className="absolute inset-0 rounded-full border border-hairline bg-surface shadow-sm"
              />
            )}
            <Icon className="relative z-10 h-3 w-3" />
            <span className="relative z-10">{label}</span>
          </button>
        );
      })}
    </div>
  );
}

```

### frontend/src/components/Toast.tsx
```tsx
import {
  createContext,
  useCallback,
  useContext,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { AnimatePresence, motion } from "motion/react";
import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";

type ToastVariant = "success" | "error" | "info";

interface ToastItem {
  id: number;
  message: string;
  variant: ToastVariant;
}

interface ToastContextValue {
  toast: (message: string, variant?: ToastVariant) => void;
}

const ToastContext = createContext<ToastContextValue | null>(null);

const ICON_MAP: Record<ToastVariant, { Icon: typeof CheckCircle2; color: string }> = {
  success: { Icon: CheckCircle2, color: "text-emerald-600 dark:text-emerald-400" },
  error: { Icon: AlertCircle, color: "text-rose-600 dark:text-rose-400" },
  info: { Icon: Info, color: "text-ink-muted" },
};

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => {
    setItems((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const toast = useCallback(
    (message: string, variant: ToastVariant = "info") => {
      const id = nextId.current++;
      setItems((prev) => [...prev.slice(-3), { id, message, variant }]);
      window.setTimeout(() => {
        dismiss(id);
      }, 3200);
    },
    [dismiss]
  );

  return (
    <ToastContext.Provider value={{ toast }}>
      {children}
      <div
        aria-live="polite"
        className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-full max-w-xs flex-col gap-2 px-4 sm:px-0"
      >
        <AnimatePresence initial={false}>
          {items.map((item) => {
            const { Icon, color } = ICON_MAP[item.variant];
            return (
              <motion.div
                key={item.id}
                layout
                initial={{ opacity: 0, y: 12, scale: 0.98 }}
                animate={{ opacity: 1, y: 0, scale: 1 }}
                exit={{ opacity: 0, y: 8, scale: 0.98 }}
                transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                className="pointer-events-auto flex items-start gap-2.5 rounded-md border border-hairline-strong bg-surface px-3 py-2.5 text-xs text-ink shadow-sm"
              >
                <Icon className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${color}`} />
                <span className="flex-1 leading-snug">{item.message}</span>
                <button
                  type="button"
                  onClick={() => dismiss(item.id)}
                  className="shrink-0 text-ink-faint transition-colors hover:text-ink"
                  aria-label="Dismiss notification"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </motion.div>
            );
          })}
        </AnimatePresence>
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  const ctx = useContext(ToastContext);
  if (!ctx) {
    throw new Error("useToast must be used inside ToastProvider");
  }
  return ctx;
}

```

### frontend/src/components/ui/Select.tsx
```tsx
import { useEffect, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";

export interface SelectOption<T extends string = string> {
  value: T;
  label: string;
  badge?: string;
  badgeTone?: "emerald" | "amber" | "neutral";
  hint?: string;
}

interface SelectProps<T extends string = string> {
  value: T;
  onChange: (value: T) => void;
  options: SelectOption<T>[];
  ariaLabel?: string;
  className?: string;
  menuClassName?: string;
  compact?: boolean;
  placement?: "bottom" | "top";
}

const BADGE_CLASSES: Record<NonNullable<SelectOption["badgeTone"]>, string> = {
  emerald:
    "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 dark:border-emerald-500/25 dark:bg-emerald-500/10 dark:text-emerald-400",
  amber:
    "border-amber-600/25 bg-amber-600/10 text-amber-700 dark:border-amber-500/25 dark:bg-amber-500/10 dark:text-amber-400",
  neutral: "border-hairline bg-subtle text-ink-muted",
};

export function Select<T extends string = string>({
  value,
  onChange,
  options,
  ariaLabel,
  className = "",
  menuClassName = "w-72",
  compact = false,
  placement = "bottom",
}: SelectProps<T>) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const selected = options.find((o) => o.value === value) ?? options[0];

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  return (
    <div ref={rootRef} className={`relative inline-block ${className}`}>
      <motion.button
        type="button"
        whileTap={{ scale: 0.98 }}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={ariaLabel}
        onClick={() => setOpen((v) => !v)}
        className={`inline-flex w-full items-center justify-between gap-2 rounded-md border border-hairline bg-canvas font-mono text-xs text-ink transition-colors hover:border-hairline-strong focus:outline-none focus-visible:border-hairline-strong focus-visible:ring-1 focus-visible:ring-hairline-strong ${
          compact ? "px-2.5 py-1" : "px-2.5 py-1.5"
        }`}
      >
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate font-medium">{selected?.label}</span>
          {selected?.badge && !compact && (
            <span
              className={`hidden rounded border px-1.5 py-0.5 text-[10px] leading-none sm:inline-flex ${
                BADGE_CLASSES[selected.badgeTone ?? "neutral"]
              }`}
            >
              {selected.badge}
            </span>
          )}
        </span>
        <ChevronDown
          className={`h-3.5 w-3.5 shrink-0 text-ink-faint transition-transform duration-150 ${
            open ? "rotate-180 text-ink" : ""
          }`}
        />
      </motion.button>

      <AnimatePresence>
        {open && (
          <motion.ul
            role="listbox"
            initial={{ opacity: 0, y: placement === "top" ? -4 : 4, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: placement === "top" ? -3 : 3, scale: 0.98 }}
            transition={{ duration: 0.14, ease: [0.22, 1, 0.36, 1] }}
            style={{ transformOrigin: placement === "top" ? "bottom left" : "top left" }}
            className={`absolute left-0 z-40 max-w-[calc(100vw-2rem)] overflow-hidden rounded-md border border-hairline-strong bg-surface p-1 shadow-lg shadow-black/15 dark:shadow-black/50 ${
              placement === "top" ? "bottom-full mb-1.5" : "mt-1.5"
            } ${menuClassName}`}
          >
            {options.map((opt) => {
              const active = opt.value === value;
              return (
                <li key={opt.value} role="option" aria-selected={active}>
                  <button
                    type="button"
                    onClick={() => {
                      onChange(opt.value);
                      setOpen(false);
                    }}
                    className={`flex w-full items-start justify-between gap-2 rounded px-2 py-1.5 text-left transition-colors ${
                      active ? "bg-subtle text-ink" : "text-ink-muted hover:bg-subtle/70 hover:text-ink"
                    }`}
                  >
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate font-mono text-xs font-medium text-ink">
                          {opt.label}
                        </span>
                        {opt.badge && (
                          <span
                            className={`rounded border px-1 py-0.5 font-mono text-[9px] font-medium leading-none ${
                              BADGE_CLASSES[opt.badgeTone ?? "neutral"]
                            }`}
                          >
                            {opt.badge}
                          </span>
                        )}
                      </div>
                      {opt.hint && (
                        <div className="mt-0.5 font-mono text-[10px] text-ink-faint">
                          {opt.hint}
                        </div>
                      )}
                    </div>
                    <Check
                      className={`mt-0.5 h-3.5 w-3.5 shrink-0 text-positive transition-opacity ${
                        active ? "opacity-100" : "opacity-0"
                      }`}
                    />
                  </button>
                </li>
              );
            })}
          </motion.ul>
        )}
      </AnimatePresence>
    </div>
  );
}

```

### frontend/src/components/ui/Switch.tsx
```tsx
import { motion } from "motion/react";

interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: string;
  accent?: "emerald" | "amber" | "ink";
  disabled?: boolean;
}

const TRACK_ON: Record<NonNullable<SwitchProps["accent"]>, string> = {
  emerald: "bg-emerald-600 dark:bg-emerald-500 border-emerald-600 dark:border-emerald-500",
  amber: "bg-amber-500 border-amber-500",
  ink: "bg-action border-action",
};

const THUMB_ON: Record<NonNullable<SwitchProps["accent"]>, string> = {
  emerald: "bg-white",
  amber: "bg-white",
  ink: "bg-action-ink",
};

export function Switch({
  checked,
  onChange,
  label,
  accent = "ink",
  disabled = false,
}: SwitchProps) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className="group inline-flex items-center gap-2 rounded-md px-1 py-0.5 text-[11px] font-medium text-ink-muted transition-colors hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong disabled:cursor-not-allowed disabled:opacity-45 select-none"
    >
      <span
        className={`relative inline-flex h-[18px] w-8 shrink-0 items-center rounded-full border p-[2px] transition-colors duration-150 ${
          checked
            ? TRACK_ON[accent]
            : "border-hairline-strong bg-subtle"
        }`}
      >
        <motion.span
          layout
          animate={{ x: checked ? 14 : 0 }}
          transition={{ type: "spring", stiffness: 500, damping: 32 }}
          className={`h-3 w-3 rounded-full shadow-sm ${
            checked ? THUMB_ON[accent] : "bg-ink-faint group-hover:bg-ink-muted"
          }`}
        />
      </span>
      <span className={checked ? "text-ink" : "text-ink-muted"}>{label}</span>
    </button>
  );
}

```

### frontend/src/components/Walkthrough.tsx
```tsx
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

```

### frontend/src/components/WorkspaceModal.tsx
```tsx
import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  KeyRound,
  Loader2,
  Lock,
  Plus,
  RotateCcw,
  ShieldCheck,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import {
  createWorkspace,
  verifyWorkspaceKey,
  type CreateWorkspaceResponse,
} from "../lib/api";
import { isValidWorkspaceKey, useWorkspace } from "../lib/workspace";
import { useToast } from "./Toast";
import { Switch } from "./ui/Switch";

interface WorkspaceModalProps {
  open: boolean;
  onClose: () => void;
}

export function WorkspaceModal({ open, onClose }: WorkspaceModalProps) {
  const { workspace, isPrivate, setWorkspace, resetToSandbox } = useWorkspace();
  const { toast } = useToast();

  const [step, setStep] = useState<"form" | "reveal" | "confirm-reset">("form");
  const [mode, setMode] = useState<"create" | "existing">("create");
  const [name, setName] = useState<string>("");
  const [existingKey, setExistingKey] = useState<string>("");
  const [existingLabel, setExistingLabel] = useState<string>("");
  const [persistLocal, setPersistLocal] = useState<boolean>(false);
  const [creating, setCreating] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<CreateWorkspaceResponse | null>(null);
  const [copied, setCopied] = useState<boolean>(false);
  const verifySeqRef = useRef<number>(0);

  useEffect(() => {
    verifySeqRef.current += 1;
    if (!open) {
      setCreating(false);
      return;
    }
    setStep("form");
    setMode("create");
    setName("");
    setExistingKey("");
    setExistingLabel("");
    setPersistLocal(false);
    setCreating(false);
    setError(null);
    setCreated(null);
    setCopied(false);
  }, [open]);

  useEffect(() => {
    if (!open || step === "reveal") return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        if (step === "confirm-reset") {
          setStep("form");
        } else {
          onClose();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, step, onClose]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (mode === "existing") {
      const key = existingKey.trim();
      const label = existingLabel.trim() || "Private Workspace";
      if (!isValidWorkspaceKey(key)) {
        setError("Invalid key format. Expected bf_live_<8 hex>_<32 hex>.");
        return;
      }
      const seq = ++verifySeqRef.current;
      setCreating(true);
      setError(null);
      try {
        const res = await verifyWorkspaceKey(key);
        if (verifySeqRef.current !== seq) return;
        setWorkspace(
          { tenantId: res.tenant_id, name: label, apiKey: key },
          persistLocal
        );
        toast(`Connected to workspace "${label}"`, "success");
        onClose();
      } catch (err) {
        if (verifySeqRef.current !== seq) return;
        const msg = err instanceof Error ? err.message : "Failed to verify workspace key";
        setError(msg);
        toast(msg, "error");
      } finally {
        if (verifySeqRef.current === seq) {
          setCreating(false);
        }
      }
      return;
    }

    const cleaned = name.trim();
    if (!cleaned) {
      setError("Enter a workspace name.");
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const ws = await createWorkspace(cleaned);
      setCreated(ws);
      setWorkspace(
        { tenantId: ws.tenant_id, name: ws.name, apiKey: ws.api_key },
        persistLocal
      );
      setStep("reveal");
      toast(`Switched to private workspace "${ws.name}"`, "success");
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to create workspace";
      setError(msg);
      toast(msg, "error");
    } finally {
      setCreating(false);
    }
  };

  const handleCopy = async () => {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.api_key);
      setCopied(true);
      toast("Workspace key copied", "success");
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      toast("Clipboard copy failed", "error");
    }
  };

  const handleResetSandbox = () => {
    verifySeqRef.current += 1;
    setCreating(false);
    resetToSandbox();
    toast("Switched back to Sandbox · Public Demo", "success");
    onClose();
  };

  return (
    <AnimatePresence>
      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.16 }}
            onClick={() => {
              if (step === "form") onClose();
              else if (step === "confirm-reset") setStep("form");
            }}
            className="absolute inset-0 bg-black/55 backdrop-blur-[1px]"
          />

          <motion.div
            role="dialog"
            aria-modal="true"
            aria-labelledby="workspace-modal-title"
            initial={{ opacity: 0, scale: 0.96, y: 8 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.96, y: 6 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="relative w-full max-w-md overflow-hidden rounded-xl border border-hairline-strong bg-surface shadow-2xl shadow-black/25 dark:shadow-black/60"
          >
            <AnimatePresence mode="wait">
              {step === "form" ? (
                <motion.form
                  key="ws-form"
                  initial={{ opacity: 0, x: -8 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0, x: -8 }}
                  transition={{ duration: 0.14 }}
                  onSubmit={(e) => void handleSubmit(e)}
                >
                  <div className="flex items-start justify-between border-b border-hairline px-5 py-4">
                    <div>
                      <h2
                        id="workspace-modal-title"
                        className="flex items-center gap-2 text-sm font-semibold text-ink"
                      >
                        <Lock className="h-3.5 w-3.5 text-positive" />
                        {mode === "create" ? "Create Private Workspace" : "Connect Existing Workspace"}
                      </h2>
                      <p className="mt-0.5 text-xs text-ink-muted">
                        {mode === "create"
                          ? "Provision an isolated tenant with its own traces, metrics, and virtual keys."
                          : "Use an existing bf_live_* key to access its isolated tenant."}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={onClose}
                      aria-label="Close workspace modal"
                      className="rounded p-1 text-ink-faint transition-colors hover:bg-subtle hover:text-ink"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  </div>

                  <div className="space-y-4 px-5 py-5">
                    <div className="flex items-center justify-between gap-2 rounded-lg border border-hairline bg-canvas px-3 py-2 font-mono text-[11px]">
                      <span className="text-ink-faint">Active:</span>
                      <span className="truncate font-medium text-ink">{workspace.name}</span>
                      {isPrivate && (
                        <button
                          type="button"
                          onClick={() => {
                            verifySeqRef.current += 1;
                            setCreating(false);
                            setStep("confirm-reset");
                          }}
                          className="ml-auto inline-flex shrink-0 items-center gap-1 rounded border border-hairline px-2 py-0.5 text-[10px] text-ink-muted transition-colors hover:border-amber-500/40 hover:text-amber-700 dark:hover:text-amber-400"
                        >
                          <RotateCcw className="h-2.5 w-2.5" />
                          Sandbox
                        </button>
                      )}
                    </div>

                    <div
                      className="grid grid-cols-2 rounded-lg border border-hairline bg-canvas p-0.5"
                      role="tablist"
                      aria-label="Workspace mode"
                    >
                      <button
                        type="button"
                        role="tab"
                        aria-selected={mode === "create"}
                        onClick={() => {
                          setMode("create");
                          setError(null);
                        }}
                        className={`relative rounded-md px-3 py-1.5 font-mono text-[11px] font-medium transition-colors ${
                          mode === "create" ? "text-action-ink" : "text-ink-muted hover:text-ink"
                        }`}
                      >
                        {mode === "create" && (
                          <motion.span
                            layoutId="ws-mode-pill"
                            transition={{ type: "spring", stiffness: 520, damping: 38, mass: 0.7 }}
                            className="absolute inset-0 rounded-md bg-action"
                          />
                        )}
                        <span className="relative z-10">Create New</span>
                      </button>
                      <button
                        type="button"
                        role="tab"
                        aria-selected={mode === "existing"}
                        onClick={() => {
                          setMode("existing");
                          setError(null);
                        }}
                        className={`relative rounded-md px-3 py-1.5 font-mono text-[11px] font-medium transition-colors ${
                          mode === "existing" ? "text-action-ink" : "text-ink-muted hover:text-ink"
                        }`}
                      >
                        {mode === "existing" && (
                          <motion.span
                            layoutId="ws-mode-pill"
                            transition={{ type: "spring", stiffness: 520, damping: 38, mass: 0.7 }}
                            className="absolute inset-0 rounded-md bg-action"
                          />
                        )}
                        <span className="relative z-10">Enter Existing Key</span>
                      </button>
                    </div>

                    {mode === "create" ? (
                      <label className="block space-y-1.5">
                        <span className="font-mono text-[11px] font-medium text-ink">
                          Workspace Name
                        </span>
                        <input
                          type="text"
                          maxLength={80}
                          value={name}
                          onChange={(e) => setName(e.target.value)}
                          placeholder="e.g. Acme Staging"
                          className="input-field w-full text-xs"
                          required
                          autoFocus
                        />
                      </label>
                    ) : (
                      <div className="space-y-3">
                        <label className="block space-y-1.5">
                          <span className="font-mono text-[11px] font-medium text-ink">
                            Workspace Key
                          </span>
                          <input
                            type="password"
                            autoComplete="off"
                            value={existingKey}
                            onChange={(e) => setExistingKey(e.target.value)}
                            placeholder="bf_live_..."
                            className="input-field w-full font-mono text-xs"
                            required
                            autoFocus
                          />
                        </label>
                        <label className="block space-y-1.5">
                          <span className="font-mono text-[11px] font-medium text-ink">
                            Label (optional)
                          </span>
                          <input
                            type="text"
                            maxLength={80}
                            value={existingLabel}
                            onChange={(e) => setExistingLabel(e.target.value)}
                            placeholder="e.g. Acme Staging"
                            className="input-field w-full text-xs"
                          />
                        </label>
                      </div>
                    )}

                    <div className="space-y-2 rounded-lg border border-hairline bg-canvas p-3">
                      <Switch
                        checked={persistLocal}
                        onChange={setPersistLocal}
                        label="Keep key across browser restarts"
                      />
                      <p className="text-[11px] leading-relaxed text-ink-faint">
                        {persistLocal ? (
                          <span className="text-amber-600 dark:text-amber-400">
                            Stored in localStorage on this device. Avoid enabling on shared or
                            public computers.
                          </span>
                        ) : (
                          "Default: stored in sessionStorage only and cleared automatically when this tab closes."
                        )}
                      </p>
                    </div>

                    <div className="flex items-start gap-2 text-[11px] leading-relaxed text-ink-faint">
                      <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-positive" />
                      <span>
                        Your workspace key is SHA-256 hashed on the server. All traces and metrics
                        are invisible to Sandbox and other tenants.
                      </span>
                    </div>

                    {error && (
                      <div className="rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 font-mono text-[11px] text-rose-600 dark:text-rose-400">
                        {error}
                      </div>
                    )}
                  </div>

                  <div className="flex items-center justify-end gap-2 border-t border-hairline bg-canvas/50 px-5 py-3">
                    <button type="button" onClick={onClose} className="btn-secondary">
                      Cancel
                    </button>
                    <motion.button
                      type="submit"
                      whileTap={{ scale: 0.97 }}
                      disabled={creating}
                      className="btn-primary"
                    >
                      {creating ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : mode === "create" ? (
                        <Plus className="h-3.5 w-3.5" />
                      ) : (
                        <KeyRound className="h-3.5 w-3.5" />
                      )}
                      {creating
                        ? mode === "create"
                          ? "Creating…"
                          : "Verifying…"
                        : mode === "create"
                          ? "Create Workspace"
                          : "Connect Workspace"}
                    </motion.button>
                  </div>
                </motion.form>
              ) : step === "confirm-reset" ? (
                <motion.div
                  key="ws-confirm-reset"
                  initial={{ opacity: 0, x: 8 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0, x: 8 }}
                  transition={{ duration: 0.14 }}
                >
                  <div className="border-b border-hairline px-5 py-4">
                    <h2
                      id="workspace-modal-title"
                      className="flex items-center gap-2 text-sm font-semibold text-ink"
                    >
                      <AlertTriangle className="h-4 w-4 text-amber-500" />
                      Switch back to Sandbox?
                    </h2>
                    <p className="mt-0.5 text-xs text-ink-muted">
                      Active workspace: <span className="font-mono text-ink">{workspace.name}</span>
                    </p>
                  </div>

                  <div className="space-y-3 px-5 py-5">
                    <div className="flex items-start gap-2 rounded-md border border-amber-500/35 bg-amber-500/10 px-3 py-2.5 text-[11px] leading-relaxed text-amber-700 dark:text-amber-300">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>
                        Switching back to Sandbox clears your stored <code className="font-mono">bf_live_*</code> key from this browser. Make sure you have saved it elsewhere if you want to return to this workspace later.
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center justify-end gap-2 border-t border-hairline bg-canvas/50 px-5 py-3">
                    <button
                      type="button"
                      onClick={() => setStep("form")}
                      className="btn-secondary"
                    >
                      Cancel
                    </button>
                    <motion.button
                      type="button"
                      whileTap={{ scale: 0.97 }}
                      onClick={handleResetSandbox}
                      className="inline-flex items-center gap-1.5 rounded-md bg-rose-600 px-3 py-1.5 text-xs font-medium text-white transition-colors hover:bg-rose-700"
                    >
                      <RotateCcw className="h-3.5 w-3.5" />
                      Clear key &amp; switch
                    </motion.button>
                  </div>
                </motion.div>
              ) : (
                <motion.div
                  key="ws-reveal"
                  initial={{ opacity: 0, x: 8 }}
                  animate={{ opacity: 1, x: 0 }}
                  exit={{ opacity: 0, x: 8 }}
                  transition={{ duration: 0.14 }}
                >
                  <div className="border-b border-hairline px-5 py-4">
                    <h2 id="workspace-modal-title" className="text-sm font-semibold text-ink">
                      Private workspace ready
                    </h2>
                    <p className="mt-0.5 text-xs text-ink-muted">
                      Active tenant:{" "}
                      <span className="font-mono text-ink">{created?.name}</span> (
                      <span className="font-mono text-ink-faint">{created?.tenant_id}</span>)
                    </p>
                  </div>

                  <div className="space-y-4 px-5 py-5">
                    <div className="flex items-start gap-2 rounded-md border border-amber-500/35 bg-amber-500/10 px-3 py-2.5 text-[11px] leading-relaxed text-amber-700 dark:text-amber-300">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>
                        Save this <code className="font-mono">bf_live_*</code> key now. It is shown
                        once and stored only as a SHA-256 hash.
                      </span>
                    </div>

                    <div className="flex items-center gap-2 rounded-lg border border-hairline-strong bg-canvas p-2.5">
                      <code className="flex-1 select-all break-all font-mono text-xs text-positive">
                        {created?.api_key}
                      </code>
                      <motion.button
                        type="button"
                        whileTap={{ scale: 0.95 }}
                        onClick={() => void handleCopy()}
                        className="btn-secondary shrink-0"
                      >
                        {copied ? (
                          <>
                            <Check className="h-3.5 w-3.5 text-positive" />
                            Copied
                          </>
                        ) : (
                          <>
                            <Copy className="h-3.5 w-3.5" />
                            Copy
                          </>
                        )}
                      </motion.button>
                    </div>
                  </div>

                  <div className="flex items-center justify-end border-t border-hairline bg-canvas/50 px-5 py-3">
                    <motion.button
                      type="button"
                      whileTap={{ scale: 0.97 }}
                      onClick={onClose}
                      className="btn-primary"
                    >
                      Enter Workspace
                    </motion.button>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </motion.div>
        </div>
      )}
    </AnimatePresence>
  );
}

```

### frontend/src/index.css
```css
@tailwind base;
@tailwind components;
@tailwind utilities;

:root {
  --bg-canvas: #fafafa;
  --bg-surface: #ffffff;
  --bg-subtle: #f4f4f5;
  --border-hairline: #e4e4e7;
  --border-strong: #d4d4d8;
  --text-primary: #09090b;
  --text-muted: #52525b;
  --text-faint: #71717a;
  --action-bg: #09090b;
  --action-fg: #fafafa;
  --action-hover: #27272a;
  --semantic-positive: #059669;
  --semantic-positive-soft: rgba(5, 150, 105, 0.1);
  --semantic-warning: #d97706;
  --semantic-danger: #e11d48;
  --scroll-track: #fafafa;
  --scroll-thumb: #d4d4d8;
  --scroll-thumb-hover: #a1a1aa;
}

.dark {
  --bg-canvas: #09090b;
  --bg-surface: #111113;
  --bg-subtle: #18181b;
  --border-hairline: #27272a;
  --border-strong: #3f3f46;
  --text-primary: #fafafa;
  --text-muted: #a1a1aa;
  --text-faint: #71717a;
  --action-bg: #fafafa;
  --action-fg: #09090b;
  --action-hover: #e4e4e7;
  --semantic-positive: #10b981;
  --semantic-positive-soft: rgba(16, 185, 129, 0.12);
  --semantic-warning: #f59e0b;
  --semantic-danger: #f43f5e;
  --scroll-track: #09090b;
  --scroll-thumb: #27272a;
  --scroll-thumb-hover: #3f3f46;
}

@layer base {
  html,
  body,
  #root {
    min-height: 100%;
    background-color: var(--bg-canvas);
    color: var(--text-primary);
    overflow-x: clip;
  }

  * {
    border-color: var(--border-hairline);
  }
}

@layer components {
  .metric-num {
    @apply font-mono tabular-nums tracking-tight;
  }

  .surface-panel {
    @apply border border-hairline bg-surface;
  }

  .input-field {
    @apply rounded-md border border-hairline bg-canvas px-2.5 py-1.5 text-sm text-ink placeholder:text-ink-faint outline-none transition-colors focus:border-hairline-strong;
  }

  .btn-primary {
    @apply inline-flex items-center justify-center gap-1.5 rounded-md bg-action px-3 py-1.5 text-xs font-medium text-action-ink shadow-sm transition-all duration-150 hover:bg-action-hover hover:shadow disabled:cursor-not-allowed disabled:opacity-40 disabled:shadow-none;
  }

  .btn-secondary {
    @apply inline-flex items-center justify-center gap-1.5 rounded-md border border-hairline bg-surface px-2.5 py-1.5 text-xs font-medium text-ink-muted transition-colors duration-150 hover:border-hairline-strong hover:bg-subtle hover:text-ink disabled:cursor-not-allowed disabled:opacity-40;
  }

  .kbd-cap {
    @apply inline-flex h-[18px] min-w-[18px] items-center justify-center rounded border border-hairline-strong bg-subtle px-1 font-mono text-[10px] leading-none text-ink-muted;
  }
}

/* View Transition radial theme reveal */
::view-transition-old(root),
::view-transition-new(root) {
  animation: none;
  mix-blend-mode: normal;
}

::view-transition-old(root) {
  z-index: 1;
}

::view-transition-new(root) {
  z-index: 9999;
}

/* Thin monochrome scrollbars */
::-webkit-scrollbar {
  width: 6px;
  height: 6px;
}

::-webkit-scrollbar-track {
  background: var(--scroll-track);
}

::-webkit-scrollbar-thumb {
  background: var(--scroll-thumb);
  border-radius: 3px;
}

::-webkit-scrollbar-thumb:hover {
  background: var(--scroll-thumb-hover);
}

```

### frontend/src/lib/api.ts
```ts
export const API_BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/$/, "");

export type BifrostProfile = "eco" | "balanced" | "quality" | "aggressive";
export type CacheStatus = "L1_EXACT" | "L2_SEMANTIC" | "MISS" | "BYPASS" | string;

export interface OverviewMetrics {
  tenant_id: string;
  days: number;
  total_requests: number;
  cache_hits_l1: number;
  cache_hits_l2: number;
  cache_hit_rate: number;
  tokens_orig: number;
  tokens_sent: number;
  tokens_saved: number;
  token_reduction_pct: number;
  cost_baseline_usd: number;
  cost_actual_usd: number;
  cost_saved_usd: number;
  cost_reduction_pct: number;
  avg_overhead_ms: number;
  p95_overhead_ms: number;
  avg_ttft_ms: number;
  total_redactions: number;
  routing_breakdown: {
    fast: number;
    frontier: number;
    escalated: number;
    cached: number;
  };
}

export interface TimeseriesPoint {
  date: string;
  requests: number;
  cache_hits: number;
  tokens_saved: number;
  cost_saved_usd: number;
  cost_spent_usd: number;
}

export interface TimeseriesResponse {
  tenant_id: string;
  days: number;
  series: TimeseriesPoint[];
}

export interface DiffPayload {
  original_preview?: string;
  compressed_preview?: string;
  tokens_orig?: number;
  tokens_sent?: number;
  ratio?: number;
  redaction_tags?: string[];
  [key: string]: unknown;
}

export interface TraceRecord {
  trace_id: string;
  tenant_id: string;
  created_at: string | null;
  profile: string;
  cache_status: CacheStatus;
  similarity_score: number | null;
  model_requested: string;
  model_served: string;
  escalated: boolean;
  tokens_in_orig: number;
  tokens_in_sent: number;
  tokens_saved: number;
  tokens_out: number;
  cost_baseline_usd: number;
  cost_actual_usd: number;
  cost_saved_usd: number;
  overhead_ms: number;
  ttft_ms: number;
  total_ms: number;
  redaction_count: number;
  stage_timings: Record<string, number>;
  diff_payload: DiffPayload;
}

export interface RequestListResponse {
  tenant_id: string;
  total: number;
  limit: number;
  offset: number;
  items: TraceRecord[];
}

export interface RequestFilters {
  limit?: number;
  offset?: number;
  cache_status?: string;
  model_served?: string;
  profile?: string;
  escalated?: boolean;
  q?: string;
}

export interface ApiKeyItem {
  id: string;
  key_prefix: string;
  rpm_limit: number;
  daily_budget_usd: number;
  revoked_at: string | null;
  created_at: string | null;
}

export interface CreateKeyPayload {
  rpm_limit: number;
  daily_budget_usd: number;
}

export interface CreateKeyResponse extends ApiKeyItem {
  api_key: string;
}

export interface CreateWorkspaceResponse {
  tenant_id: string;
  name: string;
  api_key: string;
  key_prefix: string;
}

let getAuthToken: () => string | null = () => null;

export function setAuthTokenProvider(provider: () => string | null): void {
  getAuthToken = provider;
}

function authHeader(): Record<string, string> {
  const token = getAuthToken();
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export interface RouterMeta {
  feature_version?: string;
  embedding_model?: string;
  embedding_dim?: number;
  structural_features?: string[];
  total_feature_dim?: number;
  metrics?: Record<string, number>;
  profile_thresholds?: Record<string, number>;
  escalation_margin?: number;
  onnx_size_bytes?: number;
  dataset?: { total: number; fast: number; frontier: number; [key: string]: unknown };
  [key: string]: unknown;
}

export interface CircuitBreakerSnapshot {
  state: "closed" | "open" | "half_open";
  consecutive_failures: number;
  seconds_until_retry: number;
}

export interface SystemStatus {
  sandbox_mode: boolean;
  embedder_mode: string;
  router_ready: boolean;
  router_meta: RouterMeta | null;
  cache_entries_in_memory: number;
  cache_stats: {
    entries_in_memory: number;
    tenants_in_memory?: number;
    max_global_entries?: number;
    max_entries_per_tenant?: number;
    ttl_seconds?: number;
  };
  circuit_breakers: Record<string, CircuitBreakerSnapshot>;
}

export interface BifrostHeaders {
  traceId: string | null;
  mode: string | null;
  cache: string | null;
  similarity: string | null;
  modelServed: string | null;
  tokensSaved: string | null;
  costSavedUsd: string | null;
  overheadMs: string | null;
  redactions: string | null;
  complexityScore: string | null;
  escalated: string | null;
}

export function extractBifrostHeaders(headers: Headers): BifrostHeaders {
  return {
    traceId: headers.get("X-Bifrost-Trace-Id"),
    mode: headers.get("X-Bifrost-Mode"),
    cache: headers.get("X-Bifrost-Cache"),
    similarity: headers.get("X-Bifrost-Similarity"),
    modelServed: headers.get("X-Bifrost-Model-Served"),
    tokensSaved: headers.get("X-Bifrost-Tokens-Saved"),
    costSavedUsd: headers.get("X-Bifrost-Cost-Saved-Usd"),
    overheadMs: headers.get("X-Bifrost-Overhead-Ms"),
    redactions: headers.get("X-Bifrost-Redactions"),
    complexityScore: headers.get("X-Bifrost-Complexity-Score"),
    escalated: headers.get("X-Bifrost-Escalated"),
  };
}

function extractErrorDetail(data: unknown, fallback: string): string {
  if (!data || typeof data !== "object") return fallback;
  const record = data as { detail?: unknown; error?: { message?: unknown } };
  if (typeof record.detail === "string" && record.detail.trim()) {
    return record.detail;
  }
  if (Array.isArray(record.detail)) {
    const msgs = record.detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "msg" in item) {
          const msg = (item as { msg?: unknown }).msg;
          return typeof msg === "string" ? msg : null;
        }
        return null;
      })
      .filter((m): m is string => Boolean(m && m.trim()));
    if (msgs.length > 0) return msgs.join("; ");
  }
  if (typeof record.error?.message === "string" && record.error.message.trim()) {
    return record.error.message;
  }
  return fallback;
}

async function fetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE_URL}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...authHeader(),
      ...(init?.headers ?? {}),
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data: unknown = await res.json();
      detail = extractErrorDetail(data, detail);
    } catch {
      // Keep status text fallback when response body is not JSON.
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export function getOverview(days = 7): Promise<OverviewMetrics> {
  return fetchJson(`/api/metrics/overview?days=${days}`);
}

export function getTimeseries(days = 14): Promise<TimeseriesResponse> {
  return fetchJson(`/api/metrics/timeseries?days=${days}`);
}

export function getRequests(filters: RequestFilters = {}): Promise<RequestListResponse> {
  const params = new URLSearchParams();
  params.set("limit", String(filters.limit ?? 25));
  params.set("offset", String(filters.offset ?? 0));
  if (filters.cache_status) params.set("cache_status", filters.cache_status);
  if (filters.model_served) params.set("model_served", filters.model_served);
  if (filters.profile) params.set("profile", filters.profile);
  if (filters.escalated !== undefined) params.set("escalated", String(filters.escalated));
  if (filters.q?.trim()) params.set("q", filters.q.trim());
  return fetchJson(`/api/requests?${params.toString()}`);
}

export function getRequestDetail(traceId: string, signal?: AbortSignal): Promise<TraceRecord> {
  return fetchJson(`/api/requests/${encodeURIComponent(traceId)}`, { signal });
}

export function getKeys(): Promise<ApiKeyItem[]> {
  return fetchJson("/api/keys");
}

export function createKey(payload: CreateKeyPayload): Promise<CreateKeyResponse> {
  return fetchJson("/api/keys", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function revokeKey(keyId: string): Promise<ApiKeyItem> {
  return fetchJson(`/api/keys/${encodeURIComponent(keyId)}`, {
    method: "DELETE",
  });
}

export async function verifyWorkspaceKey(apiKey: string): Promise<{ tenant_id: string }> {
  const res = await fetch(`${API_BASE_URL}/api/metrics/overview?days=1`, {
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${apiKey.trim()}`,
    },
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data: unknown = await res.json();
      detail = extractErrorDetail(data, detail);
    } catch {
      // Keep status text fallback when response body is not JSON.
    }
    throw new Error(detail);
  }
  return (await res.json()) as { tenant_id: string };
}

export function createWorkspace(name: string): Promise<CreateWorkspaceResponse> {
  return fetchJson("/api/workspaces", {
    method: "POST",
    body: JSON.stringify({ name }),
  });
}

export function getSystemStatus(): Promise<SystemStatus> {
  return fetchJson("/api/system/status");
}

export type ChatRole = "system" | "user" | "assistant";

export interface ChatMessage {
  role: ChatRole;
  content: string;
}

export interface ChatCompletionParams {
  model: string;
  messages?: ChatMessage[];
  prompt?: string;
  profile: BifrostProfile;
  stream: boolean;
  cacheBypass: boolean;
  routePin: boolean;
  // In-memory BYOK only — never persist these to localStorage or sessionStorage.
  providerKey?: string;
  upstreamUrl?: string;
}

export interface ChatCompletionCallbacks {
  onHeaders: (headers: BifrostHeaders) => void;
  onChunk: (textDelta: string) => void;
  onDone: () => void;
  signal?: AbortSignal;
}

export class ApiError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export async function runChatCompletion(
  params: ChatCompletionParams,
  callbacks: ChatCompletionCallbacks
): Promise<void> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    "X-Bifrost-Profile": params.profile,
    ...authHeader(),
  };
  if (params.cacheBypass) headers["X-Bifrost-Cache-Bypass"] = "true";
  if (params.routePin) headers["X-Bifrost-Route"] = "pinned";
  if (params.providerKey?.trim()) headers["X-Provider-Key"] = params.providerKey.trim();
  if (params.upstreamUrl?.trim()) headers["X-Upstream-URL"] = params.upstreamUrl.trim();

  const res = await fetch(`${API_BASE_URL}/v1/chat/completions`, {
    method: "POST",
    headers,
    signal: callbacks.signal,
    body: JSON.stringify({
      model: params.model,
      messages: params.messages ?? [{ role: "user", content: params.prompt ?? "" }],
      stream: params.stream,
    }),
  });

  const bifrostHeaders = extractBifrostHeaders(res.headers);
  if (res.ok || bifrostHeaders.traceId) {
    callbacks.onHeaders(bifrostHeaders);
  }

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const err: unknown = await res.json();
      detail = extractErrorDetail(err, detail);
    } catch {
      // Keep status code error.
    }
    throw new ApiError(detail, res.status);
  }

  const contentType = res.headers.get("content-type") || "";
  if (!params.stream || !contentType.includes("text/event-stream")) {
    const data = (await res.json()) as {
      choices?: Array<{ message?: { content?: string } }>;
    };
    const text = data.choices?.[0]?.message?.content ?? "";
    if (text) callbacks.onChunk(text);
    callbacks.onDone();
    return;
  }

  if (!res.body) {
    throw new Error("Streaming response body is unavailable");
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let sawDone = false;

  const processLine = (rawLine: string): boolean => {
    const line = rawLine.trim();
    if (!line.startsWith("data:")) return false;
    const payload = line.slice(5).trim();
    if (!payload) return false;
    if (payload === "[DONE]") {
      sawDone = true;
      return true;
    }

    let parsed: {
      error?: { message?: string } | string;
      choices?: Array<{ delta?: { content?: string } }>;
    } | null = null;
    try {
      parsed = JSON.parse(payload) as {
        error?: { message?: string } | string;
        choices?: Array<{ delta?: { content?: string } }>;
      };
    } catch {
      // Ignore malformed keepalive/partial SSE frames.
      return false;
    }

    if (parsed?.error) {
      const errMsg =
        typeof parsed.error === "string"
          ? parsed.error
          : parsed.error.message || "Streaming request failed";
      throw new Error(errMsg);
    }

    const delta = parsed?.choices?.[0]?.delta?.content;
    if (delta) callbacks.onChunk(delta);
    return false;
  };

  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";

      for (const rawLine of lines) {
        if (processLine(rawLine)) {
          callbacks.onDone();
          return;
        }
      }
    }

    buffer += decoder.decode();
    if (buffer.trim()) {
      processLine(buffer);
    }

    if (!sawDone) {
      throw new Error("Stream ended unexpectedly before completion");
    }
    callbacks.onDone();
  } finally {
    reader.releaseLock();
  }
}

```

### frontend/src/lib/format.ts
```ts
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

```

### frontend/src/lib/theme.tsx
```tsx
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type MouseEvent,
  type ReactNode,
} from "react";
import { flushSync } from "react-dom";

export type Theme = "dark" | "light";

const STORAGE_KEY = "bifrost-theme";

interface ThemeContextValue {
  theme: Theme;
  setTheme: (next: Theme) => void;
  toggleTheme: (event?: MouseEvent<HTMLElement>) => void;
}

const ThemeContext = createContext<ThemeContextValue | null>(null);

function resolveInitialTheme(): Theme {
  if (typeof window === "undefined") return "dark";
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored === "light" || stored === "dark") return stored;
    if (window.matchMedia?.("(prefers-color-scheme: light)").matches) return "light";
  } catch {
    // Fall back to dark if localStorage is blocked.
  }
  return "dark";
}

function applyThemeClass(theme: Theme) {
  const root = document.documentElement;
  root.classList.toggle("dark", theme === "dark");
  root.style.colorScheme = theme;
}

interface ViewTransitionLike {
  ready: Promise<void>;
}

type DocWithViewTransition = Document & {
  startViewTransition?: (callback: () => void) => ViewTransitionLike;
};

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(resolveInitialTheme);

  useEffect(() => {
    applyThemeClass(theme);
    try {
      window.localStorage.setItem(STORAGE_KEY, theme);
    } catch {
      // Ignore storage write errors.
    }
  }, [theme]);

  const setTheme = useCallback((next: Theme) => {
    setThemeState(next);
  }, []);

  const toggleTheme = useCallback(
    (event?: MouseEvent<HTMLElement>) => {
      const next: Theme = theme === "dark" ? "light" : "dark";
      const prefersReduced =
        window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;
      const doc = document as DocWithViewTransition;

      if (!doc.startViewTransition || prefersReduced) {
        setThemeState(next);
        return;
      }

      const x = event?.clientX ?? window.innerWidth / 2;
      const y = event?.clientY ?? window.innerHeight / 2;
      const maxRadius = Math.hypot(
        Math.max(x, window.innerWidth - x),
        Math.max(y, window.innerHeight - y)
      );

      const transition = doc.startViewTransition(() => {
        flushSync(() => {
          setThemeState(next);
        });
        applyThemeClass(next);
      });

      void transition.ready.then(() => {
        document.documentElement.animate(
          {
            clipPath: [
              `circle(0px at ${x}px ${y}px)`,
              `circle(${maxRadius}px at ${x}px ${y}px)`,
            ],
          },
          {
            duration: 240,
            easing: "cubic-bezier(0.22, 1, 0.36, 1)",
            pseudoElement: "::view-transition-new(root)",
          }
        );
      });
    },
    [theme]
  );

  return (
    <ThemeContext.Provider value={{ theme, setTheme, toggleTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext);
  if (!ctx) {
    throw new Error("useTheme must be used inside ThemeProvider");
  }
  return ctx;
}

```

### frontend/src/lib/workspace.tsx
```tsx
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { setAuthTokenProvider } from "./api";

export const SANDBOX_WORKSPACE_NAME = "Sandbox · Public Demo";
const STORAGE_KEY = "bifrost_workspace";
export const WORKSPACE_KEY_REGEX = /^bf_live_[0-9a-f]{8}_[0-9a-f]{32}$/;

export function isValidWorkspaceKey(raw: string): boolean {
  return WORKSPACE_KEY_REGEX.test(raw.trim());
}

export interface ActiveWorkspace {
  tenantId: string;
  name: string;
  apiKey: string | null;
  persisted: boolean;
}

const DEFAULT_WORKSPACE: ActiveWorkspace = {
  tenantId: "sandbox",
  name: SANDBOX_WORKSPACE_NAME,
  apiKey: null,
  persisted: false,
};

function readStoredWorkspace(): ActiveWorkspace {
  if (typeof window === "undefined") return DEFAULT_WORKSPACE;
  const tryParse = (raw: string | null, persisted: boolean): ActiveWorkspace | null => {
    if (!raw) return null;
    try {
      const parsed = JSON.parse(raw) as Partial<ActiveWorkspace>;
      if (
        typeof parsed.tenantId === "string" &&
        typeof parsed.name === "string" &&
        typeof parsed.apiKey === "string" &&
        parsed.apiKey.startsWith("bf_live_")
      ) {
        return {
          tenantId: parsed.tenantId,
          name: parsed.name,
          apiKey: parsed.apiKey,
          persisted,
        };
      }
    } catch {
      // Ignore corrupt storage values.
    }
    return null;
  };

  try {
    const fromSession = tryParse(window.sessionStorage.getItem(STORAGE_KEY), false);
    if (fromSession) return fromSession;
  } catch {
    // Ignore storage access errors.
  }

  try {
    const fromLocal = tryParse(window.localStorage.getItem(STORAGE_KEY), true);
    if (fromLocal) return fromLocal;
  } catch {
    // Ignore storage access errors.
  }

  return DEFAULT_WORKSPACE;
}

interface WorkspaceContextValue {
  workspace: ActiveWorkspace;
  isPrivate: boolean;
  setWorkspace: (
    next: { tenantId: string; name: string; apiKey: string },
    persist: boolean
  ) => void;
  resetToSandbox: () => void;
}

const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function WorkspaceProvider({ children }: { children: ReactNode }) {
  const [workspace, setWorkspaceState] = useState<ActiveWorkspace>(() => {
    const initial = readStoredWorkspace();
    setAuthTokenProvider(() => initial.apiKey);
    return initial;
  });

  useEffect(() => {
    setAuthTokenProvider(() => workspace.apiKey);
  }, [workspace.apiKey]);

  const setWorkspace = useCallback(
    (next: { tenantId: string; name: string; apiKey: string }, persist: boolean) => {
      const payload = JSON.stringify({
        tenantId: next.tenantId,
        name: next.name,
        apiKey: next.apiKey,
      });
      try {
        if (persist) {
          window.localStorage.setItem(STORAGE_KEY, payload);
          window.sessionStorage.removeItem(STORAGE_KEY);
        } else {
          window.sessionStorage.setItem(STORAGE_KEY, payload);
          window.localStorage.removeItem(STORAGE_KEY);
        }
      } catch {
        // Keep in-memory state if storage is unavailable.
      }
      setAuthTokenProvider(() => next.apiKey);
      setWorkspaceState({
        tenantId: next.tenantId,
        name: next.name,
        apiKey: next.apiKey,
        persisted: persist,
      });
    },
    []
  );

  const resetToSandbox = useCallback(() => {
    try {
      window.sessionStorage.removeItem(STORAGE_KEY);
      window.localStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore storage access errors.
    }
    setAuthTokenProvider(() => null);
    setWorkspaceState(DEFAULT_WORKSPACE);
  }, []);

  const value = useMemo<WorkspaceContextValue>(
    () => ({
      workspace,
      isPrivate: Boolean(workspace.apiKey),
      setWorkspace,
      resetToSandbox,
    }),
    [workspace, setWorkspace, resetToSandbox]
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
}

export function useWorkspace(): WorkspaceContextValue {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return ctx;
}

```

### frontend/src/main.tsx
```tsx
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { MotionConfig } from "motion/react";
import { ThemeProvider } from "./lib/theme";
import { WorkspaceProvider } from "./lib/workspace";
import { ToastProvider } from "./components/Toast";
import { ErrorBoundary } from "./components/ErrorBoundary";
import App from "./App";
import "./index.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <MotionConfig reducedMotion="user">
      <ThemeProvider>
        <WorkspaceProvider>
          <ToastProvider>
            <ErrorBoundary>
              <App />
            </ErrorBoundary>
          </ToastProvider>
        </WorkspaceProvider>
      </ThemeProvider>
    </MotionConfig>
  </StrictMode>
);

```

### frontend/src/pages/KeysPage.tsx
```tsx
import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  HelpCircle,
  KeyRound,
  Loader2,
  Plus,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { createKey, getKeys, revokeKey, type ApiKeyItem } from "../lib/api";
import { formatDateTime, formatUsd } from "../lib/format";
import { useWorkspace } from "../lib/workspace";
import { useToast } from "../components/Toast";

interface KeysPageProps {
  onOpenGuide: () => void;
}

export function KeysPage({ onOpenGuide }: KeysPageProps) {
  const { workspace, isPrivate } = useWorkspace();
  const { toast } = useToast();
  const [keys, setKeys] = useState<ApiKeyItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Modal state: "closed" | "form" | "reveal"
  const [modalStep, setModalStep] = useState<"closed" | "form" | "reveal">("closed");
  const [rpmLimit, setRpmLimit] = useState<string>("60");
  const [dailyBudget, setDailyBudget] = useState<string>("5.0");
  const [formError, setFormError] = useState<string | null>(null);
  const [creating, setCreating] = useState<boolean>(false);
  const [newRawKey, setNewRawKey] = useState<string | null>(null);
  const [copied, setCopied] = useState<boolean>(false);

  // Inline revoke confirmation
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  const load = useCallback(
    async (notify = false) => {
      setLoading(true);
      setError(null);
      try {
        const data = await getKeys();
        setKeys(data);
        if (notify) toast("Virtual keys refreshed", "success");
      } catch (err) {
        const message = err instanceof Error ? err.message : "Failed to load virtual keys";
        setError(message);
        if (notify) toast(message, "error");
      } finally {
        setLoading(false);
      }
    },
    [toast]
  );

  useEffect(() => {
    void load(false);
  }, [load]);

  // Allow Escape to close modal during form step only (avoid accidentally discarding revealed secret)
  useEffect(() => {
    if (modalStep !== "form") return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setModalStep("closed");
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [modalStep]);

  const openCreateModal = () => {
    setFormError(null);
    setRpmLimit("60");
    setDailyBudget("5.0");
    setNewRawKey(null);
    setCopied(false);
    setModalStep("form");
  };

  const closeModal = () => {
    setModalStep("closed");
    setNewRawKey(null);
    setCopied(false);
    setFormError(null);
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    const rpm = Number(rpmLimit);
    const budget = Number(dailyBudget);
    if (!Number.isInteger(rpm) || rpm < 1 || rpm > 1000) {
      setFormError("RPM limit must be an integer between 1 and 1000.");
      return;
    }
    if (!Number.isFinite(budget) || budget < 0.1 || budget > 1000) {
      setFormError("Daily budget must be between $0.10 and $1000.00.");
      return;
    }
    setCreating(true);
    try {
      const created = await createKey({ rpm_limit: rpm, daily_budget_usd: budget });
      setNewRawKey(created.api_key);
      setCopied(false);
      setModalStep("reveal");
      toast("Virtual key created — save it now", "success");
      await load(false);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to create key";
      setFormError(msg);
      toast(msg, "error");
    } finally {
      setCreating(false);
    }
  };

  const handleCopy = async () => {
    if (!newRawKey) return;
    try {
      await navigator.clipboard.writeText(newRawKey);
      setCopied(true);
      toast("API key copied to clipboard", "success");
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      toast("Clipboard copy failed — copy the key manually.", "error");
    }
  };

  const handleRevoke = async (keyId: string) => {
    setRevokingId(keyId);
    setError(null);
    try {
      await revokeKey(keyId);
      setConfirmRevokeId(null);
      toast("Virtual key revoked", "success");
      await load(false);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to revoke key";
      setError(msg);
      toast(msg, "error");
    } finally {
      setRevokingId(null);
    }
  };

  const activeCount = keys.filter((k) => k.revoked_at === null).length;

  return (
    <div className="flex flex-col">
      {/* Clean Stripe-style Header */}
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-hairline px-5 py-5 lg:px-7">
        <div>
          <h1 className="text-base font-semibold tracking-tight text-ink">Virtual Keys</h1>
          <p className="mt-0.5 text-xs text-ink-muted">
            Keys are SHA-256 hashed; raw secrets are shown once.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <motion.button
            type="button"
            whileTap={{ scale: 0.96 }}
            onClick={() => void load(true)}
            className="btn-secondary"
            disabled={loading}
            aria-label="Refresh keys"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            <span className="hidden sm:inline">Refresh</span>
          </motion.button>
          <motion.button
            type="button"
            whileTap={isPrivate ? { scale: 0.97 } : undefined}
            data-tour="keys-create"
            onClick={openCreateModal}
            disabled={!isPrivate}
            title={
              isPrivate
                ? "Create a new virtual key"
                : "Sandbox keys are read-only — create a Private Workspace from the sidebar to mint keys"
            }
            className="btn-primary disabled:cursor-not-allowed disabled:opacity-50"
          >
            <Plus className="h-3.5 w-3.5" />
            Create Virtual Key
          </motion.button>
          <button
            type="button"
            onClick={onOpenGuide}
            aria-label="Virtual Keys guide"
            title="Virtual Keys guide"
            className="inline-flex h-[30px] w-[30px] items-center justify-center rounded-md border border-hairline bg-canvas text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
          >
            <HelpCircle className="h-3.5 w-3.5" />
          </button>
        </div>
      </header>

      {/* Subtle summary + explicit security trust bar */}
      <div
        data-tour="keys-trust"
        className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-surface px-5 py-2.5 lg:px-7"
      >
        <div className="flex items-center gap-4 font-mono text-[11px] text-ink-faint">
          <span>
            <strong className="font-medium text-ink">{activeCount}</strong> active
          </span>
          <span className="opacity-40">·</span>
          <span>
            <strong className="font-medium text-ink">{keys.length}</strong> total
          </span>
        </div>
        <p className="inline-flex items-center gap-1.5 text-[11px] text-ink-muted">
          <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-positive" />
          <span>
            Provider keys stay in browser RAM only (never stored or logged). Virtual keys are
            SHA-256 hashed. Prompts are PII-redacted before caching or storage.
          </span>
        </p>
      </div>

      {!isPrivate && (
        <div className="flex items-center gap-2 border-b border-amber-500/25 bg-amber-500/10 px-5 py-2 font-mono text-[11px] text-amber-700 dark:text-amber-300 lg:px-7">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
          <span>
            Sandbox keys are read-only — create a Private Workspace from the sidebar to mint keys
          </span>
        </div>
      )}

      {error && (
        <div className="border-b border-rose-500/30 bg-rose-500/10 px-5 py-2.5 font-mono text-xs text-rose-600 dark:text-rose-400 lg:px-7">
          {error}
        </div>
      )}

      {/* Clean API Keys Table */}
      <div data-tour="keys-table" className="overflow-x-auto border-b border-hairline">
        <table className="w-full min-w-[680px] text-left text-xs">
          <thead className="border-b border-hairline bg-surface font-mono text-[10px] uppercase tracking-wider text-ink-faint">
            <tr>
              <th className="px-5 py-2.5 font-medium lg:pl-7">Key Prefix</th>
              <th className="px-3 py-2.5 font-medium">Status</th>
              <th className="px-3 py-2.5 text-right font-medium">Rate Limit</th>
              <th className="px-3 py-2.5 text-right font-medium">Daily Budget</th>
              <th className="px-3 py-2.5 font-medium">Created</th>
              <th className="px-5 py-2.5 text-right font-medium lg:pr-7">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline">
            {keys.length === 0 ? (
              <tr>
                <td colSpan={6} className="px-5 py-14 text-center">
                  <div className="mx-auto flex max-w-sm flex-col items-center gap-2">
                    <KeyRound className="h-5 w-5 text-ink-faint" />
                    <p className="font-mono text-xs text-ink-muted">
                      {loading ? "Loading virtual keys…" : "No virtual keys issued yet."}
                    </p>
                    {!loading && isPrivate && (
                      <button
                        type="button"
                        onClick={openCreateModal}
                        className="mt-1 font-mono text-[11px] font-medium text-ink underline underline-offset-4 hover:opacity-80"
                      >
                        Create your first key
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ) : (
              keys.map((k) => {
                const active = k.revoked_at === null;
                const isActiveWorkspaceKey = Boolean(
                  workspace.apiKey && workspace.apiKey.startsWith(`${k.key_prefix}_`)
                );
                const confirming = confirmRevokeId === k.id;
                const revoking = revokingId === k.id;

                return (
                  <tr key={k.id} className="transition-colors hover:bg-subtle/50">
                    <td className="px-5 py-3 lg:pl-7">
                      <div className="inline-flex items-center gap-2">
                        <code className="inline-flex items-center rounded-md border border-hairline bg-canvas px-2 py-1 font-mono text-[11px] text-ink">
                          {k.key_prefix}_••••
                        </code>
                        {isActiveWorkspaceKey && (
                          <span className="rounded border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] font-medium text-amber-700 dark:text-amber-400">
                            In use
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      {active ? (
                        <span className="inline-flex items-center gap-1.5 font-mono text-[11px] font-medium text-positive">
                          <span className="relative flex h-2 w-2">
                            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
                            <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-500" />
                          </span>
                          Active
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1.5 font-mono text-[11px] text-ink-faint">
                          <span className="h-2 w-2 rounded-full bg-zinc-400/60 dark:bg-zinc-600" />
                          Revoked
                        </span>
                      )}
                    </td>
                    <td className="metric-num px-3 py-3 text-right text-ink-muted">
                      {k.rpm_limit} RPM
                    </td>
                    <td className="metric-num px-3 py-3 text-right text-ink-muted">
                      {formatUsd(k.daily_budget_usd, 2)} / day
                    </td>
                    <td className="whitespace-nowrap px-3 py-3 font-mono text-[11px] text-ink-faint">
                      {formatDateTime(k.created_at)}
                    </td>
                    <td className="px-5 py-3 text-right lg:pr-7">
                      {active ? (
                        isActiveWorkspaceKey ? (
                          <button
                            type="button"
                            disabled
                            title="Active workspace key — switch workspaces before revoking to avoid lockout"
                            aria-label="Cannot revoke active workspace key"
                            className="cursor-not-allowed rounded-md px-2.5 py-1 font-mono text-[11px] font-medium text-ink-faint opacity-60"
                          >
                            Revoke
                          </button>
                        ) : confirming ? (
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={revoking}
                              onClick={() => setConfirmRevokeId(null)}
                              className="rounded px-2 py-1 font-mono text-[11px] text-ink-muted transition-colors hover:bg-subtle hover:text-ink"
                            >
                              Cancel
                            </button>
                            <motion.button
                              type="button"
                              whileTap={{ scale: 0.96 }}
                              disabled={revoking}
                              onClick={() => void handleRevoke(k.id)}
                              className="inline-flex items-center gap-1 rounded-md bg-rose-600 px-2.5 py-1 font-mono text-[11px] font-medium text-white transition-colors hover:bg-rose-700 disabled:opacity-50"
                            >
                              {revoking && <Loader2 className="h-3 w-3 animate-spin" />}
                              {revoking ? "Revoking…" : "Confirm"}
                            </motion.button>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => setConfirmRevokeId(k.id)}
                            className="rounded-md px-2.5 py-1 font-mono text-[11px] font-medium text-ink-muted transition-colors hover:bg-rose-500/10 hover:text-rose-600 dark:hover:text-rose-400"
                          >
                            Revoke
                          </button>
                        )
                      ) : (
                        <span className="font-mono text-[11px] text-ink-faint">
                          {formatDateTime(k.revoked_at)}
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Centered Animated Create / One-Time Secret Reveal Modal */}
      <AnimatePresence>
        {modalStep !== "closed" && (
          <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.16 }}
              onClick={() => {
                if (modalStep === "form") closeModal();
              }}
              className="absolute inset-0 bg-black/55 backdrop-blur-[1px]"
            />

            <motion.div
              role="dialog"
              aria-modal="true"
              aria-labelledby="key-modal-title"
              initial={{ opacity: 0, scale: 0.96, y: 8 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.96, y: 6 }}
              transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
              className="relative w-full max-w-md overflow-hidden rounded-xl border border-hairline-strong bg-surface shadow-2xl shadow-black/25 dark:shadow-black/60"
            >
              <AnimatePresence mode="wait">
                {modalStep === "form" ? (
                  <motion.form
                    key="form"
                    initial={{ opacity: 0, x: -8 }}
                    animate={{ opacity: 1, x: 0 }}
                    exit={{ opacity: 0, x: -8 }}
                    transition={{ duration: 0.14 }}
                    onSubmit={(e) => void handleCreate(e)}
                  >
                    <div className="flex items-start justify-between border-b border-hairline px-5 py-4">
                      <div>
                        <h2 id="key-modal-title" className="text-sm font-semibold text-ink">
                          Create Virtual Key
                        </h2>
                        <p className="mt-0.5 text-xs text-ink-muted">
                          Set rate limit and daily spend guardrails for this key.
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={closeModal}
                        className="rounded p-1 text-ink-faint transition-colors hover:bg-subtle hover:text-ink"
                        aria-label="Close modal"
                      >
                        <X className="h-4 w-4" />
                      </button>
                    </div>

                    <div className="space-y-4 px-5 py-5">
                      <label className="block space-y-1.5">
                        <span className="font-mono text-[11px] font-medium text-ink">
                          RPM Limit
                        </span>
                        <input
                          type="number"
                          min={1}
                          max={1000}
                          step={1}
                          value={rpmLimit}
                          onChange={(e) => setRpmLimit(e.target.value)}
                          className="input-field w-full font-mono text-xs"
                          required
                          autoFocus
                        />
                        <span className="block text-[11px] text-ink-faint">
                          Allowed requests per minute (1–1000).
                        </span>
                      </label>

                      <label className="block space-y-1.5">
                        <span className="font-mono text-[11px] font-medium text-ink">
                          Daily Budget (USD)
                        </span>
                        <input
                          type="number"
                          min={0.1}
                          max={1000}
                          step={0.1}
                          value={dailyBudget}
                          onChange={(e) => setDailyBudget(e.target.value)}
                          className="input-field w-full font-mono text-xs"
                          required
                        />
                        <span className="block text-[11px] text-ink-faint">
                          Hard daily spend cap ($0.10–$1000.00).
                        </span>
                      </label>

                      {formError && (
                        <div className="rounded-md border border-rose-500/30 bg-rose-500/10 px-3 py-2 font-mono text-[11px] text-rose-600 dark:text-rose-400">
                          {formError}
                        </div>
                      )}
                    </div>

                    <div className="flex items-center justify-end gap-2 border-t border-hairline bg-canvas/50 px-5 py-3">
                      <button type="button" onClick={closeModal} className="btn-secondary">
                        Cancel
                      </button>
                      <motion.button
                        type="submit"
                        whileTap={{ scale: 0.97 }}
                        disabled={creating}
                        className="btn-primary"
                      >
                        {creating ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Plus className="h-3.5 w-3.5" />
                        )}
                        {creating ? "Creating…" : "Create Key"}
                      </motion.button>
                    </div>
                  </motion.form>
                ) : (
                  <motion.div
                    key="reveal"
                    initial={{ opacity: 0, x: 8 }}
                    animate={{ opacity: 1, x: 0 }}
                    exit={{ opacity: 0, x: 8 }}
                    transition={{ duration: 0.14 }}
                  >
                    <div className="border-b border-hairline px-5 py-4">
                      <h2 id="key-modal-title" className="text-sm font-semibold text-ink">
                        Save your secret key
                      </h2>
                      <p className="mt-0.5 text-xs text-ink-muted">
                        This is the only time this key will be displayed.
                      </p>
                    </div>

                    <div className="space-y-4 px-5 py-5">
                      <div className="flex items-start gap-2 rounded-md border border-amber-500/35 bg-amber-500/10 px-3 py-2.5 text-[11px] leading-relaxed text-amber-700 dark:text-amber-300">
                        <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                        <span>
                          Bifrost stores only the SHA-256 hash. If you lose this key, you will need
                          to revoke it and create a new one.
                        </span>
                      </div>

                      <div className="flex items-center gap-2 rounded-lg border border-hairline-strong bg-canvas p-2.5">
                        <code className="flex-1 select-all break-all font-mono text-xs text-positive">
                          {newRawKey}
                        </code>
                        <motion.button
                          type="button"
                          whileTap={{ scale: 0.95 }}
                          onClick={() => void handleCopy()}
                          className="btn-secondary shrink-0"
                        >
                          {copied ? (
                            <>
                              <Check className="h-3.5 w-3.5 text-positive" />
                              Copied
                            </>
                          ) : (
                            <>
                              <Copy className="h-3.5 w-3.5" />
                              Copy
                            </>
                          )}
                        </motion.button>
                      </div>
                    </div>

                    <div className="flex items-center justify-end border-t border-hairline bg-canvas/50 px-5 py-3">
                      <motion.button
                        type="button"
                        whileTap={{ scale: 0.97 }}
                        onClick={closeModal}
                        className="btn-primary"
                      >
                        I&apos;ve saved this key
                      </motion.button>
                    </div>
                  </motion.div>
                )}
              </AnimatePresence>
            </motion.div>
          </div>
        )}
      </AnimatePresence>
    </div>
  );
}

```

### frontend/src/pages/NotFoundPage.tsx
```tsx
import { ArrowLeft } from "lucide-react";
import { motion } from "motion/react";

interface NotFoundPageProps {
  route: string;
  onGoHome: () => void;
}

export function NotFoundPage({ route, onGoHome }: NotFoundPageProps) {
  return (
    <div className="flex min-h-[60vh] flex-col items-start justify-center px-6 py-12">
      <span className="font-mono text-xs text-ink-faint">404</span>
      <h1 className="mt-1 text-xl font-semibold tracking-tight text-ink">View not found</h1>
      <p className="mt-1.5 max-w-md text-xs text-ink-muted">
        No console route matches <code className="font-mono text-ink">#{route}</code>.
      </p>
      <motion.button
        type="button"
        whileTap={{ scale: 0.98 }}
        onClick={onGoHome}
        className="btn-primary mt-5"
      >
        <ArrowLeft className="h-3.5 w-3.5" />
        Return to Overview
      </motion.button>
    </div>
  );
}

```

### frontend/src/pages/OverviewPage.tsx
```tsx
import { useCallback, useEffect, useMemo, useState } from "react";
import { ArrowRight, HelpCircle, RefreshCw, X } from "lucide-react";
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

export function OverviewPage({ status, onOpenPlayground, onOpenGuide }: OverviewPageProps) {
  const { theme } = useTheme();
  const { toast } = useToast();
  const [days, setDays] = useState<number>(7);
  const [overview, setOverview] = useState<OverviewMetrics | null>(null);
  const [timeseries, setTimeseries] = useState<TimeseriesResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [bannerOpen, setBannerOpen] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("bifrost_banner_collapsed") !== "1";
    } catch {
      return true;
    }
  });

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
      try {
        const [ov, ts] = await Promise.all([getOverview(days), getTimeseries(days)]);
        setOverview(ov);
        setTimeseries(ts);
        if (notify) toast("Telemetry refreshed", "success");
      } catch (err) {
        const message = err instanceof Error ? err.message : "Failed to load metrics";
        setError(message);
        if (notify) toast(message, "error");
      } finally {
        setLoading(false);
      }
    },
    [days, toast]
  );

  useEffect(() => {
    void load(false);
  }, [load]);

  const isDark = theme === "dark";
  const palette = useMemo(
    () => ({
      grid: isDark ? "#27272a" : "#e4e4e7",
      axis: "#71717a",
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

  return (
    <div className="flex flex-col">
      {/* Header bar */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline px-5 py-3.5 lg:px-7">
        <div>
          <h1 className="text-base font-semibold tracking-tight text-ink">Overview</h1>
          <p className="text-xs text-ink-muted">
            Routing efficiency, cache hits, and token savings across the active tenant.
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
            className="overflow-hidden border-b border-hairline bg-subtle/60"
          >
            <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-2.5 lg:px-7">
              <p className="text-xs leading-relaxed text-ink-muted">
                <strong className="font-semibold text-ink">OpenAI-compatible LLM proxy</strong>
                {" · "}
                Cuts API spend via{" "}
                <span className="font-mono text-[11px] text-ink">
                  PII Redaction → L1/L2 Semantic Cache → Token Compression → ONNX Fast/Frontier
                  Routing
                </span>
              </p>
              <div className="flex shrink-0 items-center gap-2">
                <motion.button
                  type="button"
                  whileTap={{ scale: 0.97 }}
                  onClick={onOpenPlayground}
                  className="btn-primary py-1 text-xs"
                >
                  Open Playground
                  <ArrowRight className="h-3 w-3" />
                </motion.button>
                <button
                  type="button"
                  onClick={onOpenGuide}
                  className="btn-secondary py-1 text-xs"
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

      {error && (
        <div className="border-b border-rose-500/30 bg-rose-500/10 px-5 py-2.5 font-mono text-xs text-rose-600 dark:text-rose-400 lg:px-7">
          Telemetry fetch failed: {error}
        </div>
      )}

      {/* Continuous 4-column hairline KPI strip with stagger entrance */}
      <motion.section
        aria-label="Key metrics"
        data-tour="overview-kpis"
        variants={staggerRow}
        initial="hidden"
        animate="visible"
        className="grid grid-cols-1 divide-y divide-hairline border-b border-hairline bg-surface sm:grid-cols-2 sm:divide-x sm:divide-y-0 xl:grid-cols-4"
      >
        <motion.div variants={staggerItem} className="px-5 py-4 lg:px-6">
          <div className="flex items-center justify-between text-[11px] text-ink-muted">
            <span>{status?.sandbox_mode ? "Cost Reduction (Simulated)" : "Cost Reduction"}</span>
            <span className="font-mono text-[10px] text-ink-faint">{days}d</span>
          </div>
          <div className="metric-num mt-1.5 text-2xl font-semibold text-positive">
            {overview ? formatPct(overview.cost_reduction_pct) : "—"}
          </div>
          <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-[11px] text-ink-faint">
            <span className="text-positive">
              {overview ? `${formatUsd(overview.cost_saved_usd)} saved` : "—"}
            </span>
            <span>{overview ? `${formatUsd(overview.cost_actual_usd)} spend` : "—"}</span>
          </div>
        </motion.div>

        <motion.div
          variants={staggerItem}
          className="border-t border-hairline px-5 py-4 sm:border-t-0 lg:px-6"
        >
          <div className="flex items-center justify-between text-[11px] text-ink-muted">
            <span>Cache Hit Rate</span>
            <span className="font-mono text-[10px] text-ink-faint">L1 + L2</span>
          </div>
          <div className="metric-num mt-1.5 text-2xl font-semibold text-ink">
            {overview ? formatPct(overview.cache_hit_rate * 100) : "—"}
          </div>
          <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-[11px] text-ink-faint">
            <span className="text-positive">
              L1 {overview ? formatNumber(overview.cache_hits_l1) : "—"}
            </span>
            <span>L2 {overview ? formatNumber(overview.cache_hits_l2) : "—"}</span>
          </div>
        </motion.div>

        <motion.div
          variants={staggerItem}
          className="border-t border-hairline px-5 py-4 xl:border-t-0 lg:px-6"
        >
          <div className="flex items-center justify-between text-[11px] text-ink-muted">
            <span>Tokens Saved</span>
            <span className="font-mono text-[10px] text-ink-faint">compress + cache</span>
          </div>
          <div className="metric-num mt-1.5 text-2xl font-semibold text-ink">
            {overview ? formatNumber(overview.tokens_saved) : "—"}
          </div>
          <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-[11px] text-ink-faint">
            <span className="text-positive">
              {overview ? `${formatPct(overview.token_reduction_pct)} reduced` : "—"}
            </span>
            <span>{overview ? `${formatNumber(overview.tokens_orig)} orig` : "—"}</span>
          </div>
        </motion.div>

        <motion.div
          variants={staggerItem}
          className="border-t border-hairline px-5 py-4 xl:border-t-0 lg:px-6"
        >
          <div className="flex items-center justify-between text-[11px] text-ink-muted">
            <span>Gateway Overhead</span>
            <span className="font-mono text-[10px] text-ink-faint">avg</span>
          </div>
          <div className="metric-num mt-1.5 text-2xl font-semibold text-ink">
            {overview ? formatMs(overview.avg_overhead_ms) : "—"}
          </div>
          <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-[11px] text-ink-faint">
            <span>P95 {overview ? formatMs(overview.p95_overhead_ms) : "—"}</span>
            <span>TTFT {overview ? formatMs(overview.avg_ttft_ms) : "—"}</span>
          </div>
        </motion.div>
      </motion.section>

      {/* Flat Recharts Row with stagger entrance */}
      <motion.section
        variants={staggerRow}
        initial="hidden"
        animate="visible"
        className="grid grid-cols-1 divide-y divide-hairline border-b border-hairline lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] lg:divide-x lg:divide-y-0"
      >
        <motion.div variants={staggerItem} className="min-w-0 px-5 py-5 lg:px-7">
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
            {chartData.length === 0 ? (
              <div className="flex h-full items-center justify-center border border-dashed border-hairline font-mono text-xs text-ink-faint">
                No traffic recorded in this window.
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

        <motion.div variants={staggerItem} className="min-w-0 px-5 py-5 lg:px-7">
          <div className="mb-4 flex items-center justify-between gap-2">
            <div>
              <h2 className="text-[13px] font-semibold text-ink">Daily Cost Saved</h2>
              <p className="font-mono text-[11px] text-ink-faint">USD vs baseline</p>
            </div>
            <span className="font-mono text-[11px] font-medium text-positive">
              {formatUsd(maxSavedUsd)} peak
            </span>
          </div>

          <div className="h-60 w-full">
            {chartData.length === 0 ? (
              <div className="flex h-full items-center justify-center border border-dashed border-hairline font-mono text-xs text-ink-faint">
                No savings recorded yet.
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ top: 6, right: 8, left: -4, bottom: 0 }}>
                  <CartesianGrid stroke={palette.grid} vertical={false} />
                  <XAxis
                    dataKey="label"
                    tick={{ fill: palette.axis, fontSize: 11, fontFamily: "JetBrains Mono" }}
                    axisLine={{ stroke: palette.grid }}
                    tickLine={false}
                  />
                  <YAxis
                    width={56}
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

```

### frontend/src/pages/PlaygroundPage.tsx
```tsx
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
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[10px] font-medium ${
                isLiveMode
                  ? "border-amber-600/25 bg-amber-600/10 text-amber-700 dark:border-amber-500/25 dark:bg-amber-500/10 dark:text-amber-400"
                  : "border-emerald-600/25 bg-emerald-600/10 text-emerald-700 dark:border-emerald-500/25 dark:bg-emerald-500/10 dark:text-emerald-400"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  isLiveMode ? "bg-amber-500" : "bg-emerald-500"
                }`}
              />
              {isLiveMode ? "LIVE BYOK" : "SANDBOX"}
            </span>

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
                    className={`group -mx-3 flex cursor-pointer gap-3.5 rounded-xl border px-3 py-2.5 transition-colors ${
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

```

### frontend/src/pages/TracesPage.tsx
```tsx
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  Copy,
  HelpCircle,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { getRequestDetail, getRequests, type TraceRecord } from "../lib/api";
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
  onOpenGuide: () => void;
}

export function TracesPage({ onOpenGuide }: TracesPageProps) {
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
  const [selected, setSelected] = useState<TraceRecord | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const detailAbortRef = useRef<AbortController | null>(null);
  const detailSeqRef = useRef<number>(0);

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
      setLoading(true);
      setError(null);
      try {
        const res = await getRequests({
          limit: PAGE_SIZE,
          offset,
          cache_status: cacheFilter || undefined,
          profile: profileFilter || undefined,
          escalated: escalatedOnly ? true : undefined,
          q: debouncedQuery || undefined,
        });
        setItems(res.items);
        setTotal(res.total);
        if (notify) toast("Traces refreshed", "success");
      } catch (err) {
        const message = err instanceof Error ? err.message : "Failed to load traces";
        setError(message);
        if (notify) toast(message, "error");
      } finally {
        setLoading(false);
      }
    },
    [offset, cacheFilter, profileFilter, escalatedOnly, debouncedQuery, toast]
  );

  useEffect(() => {
    void load(false);
  }, [load]);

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
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-hairline px-5 py-3.5 lg:px-7">
        <div>
          <h1 className="text-base font-semibold tracking-tight text-ink">Traces</h1>
          <p className="text-xs text-ink-muted">
            Inspect gateway latency waterfalls, routing transitions, and compression diffs.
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
        className="flex flex-wrap items-center gap-2.5 border-b border-hairline bg-surface px-5 py-2.5 lg:px-7"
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

      {error && (
        <div className="border-b border-rose-500/30 bg-rose-500/10 px-5 py-2.5 font-mono text-xs text-rose-600 dark:text-rose-400 lg:px-7">
          {error}
        </div>
      )}

      {/* High-Density Scannable Log Table */}
      <div data-tour="traces-table" className="overflow-x-auto border-b border-hairline">
        <table className="w-full min-w-[840px] text-left text-xs">
          <thead className="border-b border-hairline bg-surface font-mono text-[10px] uppercase tracking-wider text-ink-faint">
            <tr>
              <th className="px-5 py-2.5 font-medium lg:pl-7">Time</th>
              <th className="px-3 py-2.5 font-medium">Trace</th>
              <th className="px-3 py-2.5 font-medium">Model Transition</th>
              <th className="px-3 py-2.5 font-medium">Cache</th>
              <th className="px-3 py-2.5 font-medium">Tokens</th>
              <th className="px-3 py-2.5 text-right font-medium">Cost Saved</th>
              <th className="px-3 py-2.5 font-medium">Overhead</th>
              <th className="px-5 py-2.5 text-right font-medium lg:pr-7">Flags</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline">
            {items.length === 0 ? (
              <tr>
                <td
                  colSpan={8}
                  className="px-5 py-12 text-center font-mono text-xs text-ink-faint"
                >
                  {loading ? "Loading traces…" : "No traces match the active filters."}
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
                    className={`cursor-pointer transition-colors hover:bg-subtle ${
                      selected?.trace_id === row.trace_id ? "bg-subtle" : ""
                    }`}
                  >
                    <td
                      className="whitespace-nowrap px-5 py-2.5 font-mono text-[11px] text-ink-muted lg:pl-7"
                      title={formatDateTime(row.created_at)}
                    >
                      {formatRelativeTime(row.created_at)}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-[11px] text-ink-faint">
                      {shortTraceId(row.trace_id)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 font-mono text-ink">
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
                    <td className="px-3 py-2.5">
                      <CacheBadge status={row.cache_status} />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px]">
                      <span className="inline-flex items-center gap-1 text-ink-muted tabular-nums">
                        <span>{formatNumber(row.tokens_in_orig)}</span>
                        <ArrowRight className="h-2.5 w-2.5 text-ink-faint" />
                        <span className="text-ink">{formatNumber(row.tokens_in_sent)}</span>
                      </span>
                      {savedPct > 0 && (
                        <span className="ml-1.5 rounded bg-emerald-600/10 px-1 py-0.5 text-[10px] font-medium text-positive dark:bg-emerald-500/10">
                          -{savedPct}%
                        </span>
                      )}
                    </td>
                    <td
                      className={`metric-num px-3 py-2.5 text-right ${
                        row.cost_saved_usd > 0 ? "text-positive font-medium" : "text-ink-faint"
                      }`}
                    >
                      {row.cost_saved_usd > 0 ? formatUsd(row.cost_saved_usd) : "$0.0000"}
                    </td>
                    <td className="px-3 py-2.5">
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
                        <span className="metric-num w-14 text-right text-[11px] text-ink-muted">
                          {formatMs(row.overhead_ms)}
                        </span>
                      </div>
                    </td>
                    <td className="px-5 py-2.5 text-right lg:pr-7">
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
              transition={{ duration: 0.16 }}
              onClick={closeDetail}
              className="absolute inset-0 bg-black/50"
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
                  <div className="mt-2.5 flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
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
                <div className="space-y-3 px-5 py-4">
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
                <div className="space-y-2.5 px-5 py-4">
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
                      No compression preview recorded for this trace.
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

```

### frontend/src/vite-env.d.ts
```ts
/// <reference types="vite/client" />

```

### frontend/tailwind.config.js
```js
/** @type {import('tailwindcss').Config} */
export default {
  darkMode: "class",
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        canvas: "var(--bg-canvas)",
        surface: "var(--bg-surface)",
        subtle: "var(--bg-subtle)",
        hairline: "var(--border-hairline)",
        "hairline-strong": "var(--border-strong)",
        ink: "var(--text-primary)",
        "ink-muted": "var(--text-muted)",
        "ink-faint": "var(--text-faint)",
        action: "var(--action-bg)",
        "action-ink": "var(--action-fg)",
        "action-hover": "var(--action-hover)",
        positive: "var(--semantic-positive)",
        "positive-soft": "var(--semantic-positive-soft)",
        warning: "var(--semantic-warning)",
        danger: "var(--semantic-danger)",
      },
      fontFamily: {
        sans: [
          "Inter",
          "ui-sans-serif",
          "system-ui",
          "-apple-system",
          "BlinkMacSystemFont",
          "sans-serif",
        ],
        mono: [
          "JetBrains Mono",
          "ui-monospace",
          "SFMono-Regular",
          "Menlo",
          "Monaco",
          "Consolas",
          "monospace",
        ],
      },
    },
  },
  plugins: [],
};

```

### frontend/tsconfig.app.json
```json
{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.app.tsbuildinfo",
    "target": "ES2022",
    "useDefineForClassFields": true,
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "isolatedModules": true,
    "moduleDetection": "force",
    "noEmit": true,
    "jsx": "react-jsx",
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true,
    "noUncheckedSideEffectImports": true
  },
  "include": ["src"]
}

```

### frontend/tsconfig.json
```json
{
  "files": [],
  "references": [
    { "path": "./tsconfig.app.json" },
    { "path": "./tsconfig.node.json" }
  ]
}

```

### frontend/tsconfig.node.json
```json
{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.node.tsbuildinfo",
    "target": "ES2022",
    "lib": ["ES2023"],
    "module": "ESNext",
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "isolatedModules": true,
    "moduleDetection": "force",
    "noEmit": true,
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true,
    "noUncheckedSideEffectImports": true
  },
  "include": ["vite.config.ts"]
}

```

### frontend/vite.config.ts
```ts
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes("node_modules")) return;
          if (id.includes("recharts") || id.includes("d3-") || id.includes("victory-vendor")) {
            return "vendor-charts";
          }
          if (id.includes("framer-motion") || id.includes("/motion/") || id.includes("motion-dom") || id.includes("motion-utils")) {
            return "vendor-motion";
          }
          if (id.includes("lucide-react")) {
            return "vendor-icons";
          }
          if (id.includes("/react/") || id.includes("/react-dom/") || id.includes("scheduler")) {
            return "vendor-react";
          }
        },
      },
    },
  },
});

```

