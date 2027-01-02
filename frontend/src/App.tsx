import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Loader2, Menu } from "lucide-react";
import {
  ApiError,
  getSystemStatus,
  isNetworkOrColdStartError,
  type BifrostProfile,
  type GatewayState,
  type SystemStatus,
} from "./lib/api";
import { useWorkspace } from "./lib/workspace";
import { MobileDrawer, Sidebar, type NavTab } from "./components/Sidebar";
import { ThemeToggle } from "./components/ThemeToggle";
import { ConnectModal } from "./components/ConnectModal";
import { WorkspaceModal } from "./components/WorkspaceModal";
import { CommandPalette } from "./components/CommandPalette";
import { Walkthrough } from "./components/Walkthrough";
import { SplashIntro } from "./components/SplashIntro";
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
  overview: "Overview · Bifrost",
  playground: "Playground · Bifrost",
  traces: "Traces · Bifrost",
  keys: "API Keys · Bifrost",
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
    <div className="flex flex-col" aria-busy="true" aria-label="Loading view">
      {/* Header bar shimmer */}
      <div className="mb-5 flex items-center justify-between gap-4 border-b border-hairline px-5 pb-4 pt-5 lg:px-7">
        <div className="space-y-2">
          <div className="h-5 w-28 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
          <div className="h-3 w-48 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
        </div>
        <div className="flex items-center gap-2">
          <div className="h-7 w-24 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
          <div className="h-7 w-20 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
        </div>
      </div>

      {/* 4-column KPI shimmer strip */}
      <div className="grid grid-cols-1 divide-y divide-hairline border-y border-hairline bg-surface sm:grid-cols-2 sm:divide-x sm:divide-y-0 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="space-y-3 px-5 py-4 lg:px-6">
            <div className="h-3 w-24 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
            <div className="h-7 w-20 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
            <div className="h-3 w-32 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
          </div>
        ))}
      </div>

      {/* Content block shimmer */}
      <div className="grid grid-cols-1 divide-y divide-hairline border-b border-hairline lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)] lg:divide-x lg:divide-y-0">
        <div className="px-5 py-5 lg:px-7">
          <div className="mb-4 h-4 w-36 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
          <div className="h-60 w-full animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
        </div>
        <div className="px-5 py-5 lg:px-7">
          <div className="mb-4 h-4 w-28 animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
          <div className="h-60 w-full animate-pulse rounded-md bg-zinc-200/70 dark:bg-white/[0.05]" />
        </div>
      </div>
    </div>
  );
}

const STATUS_POLL_MS = 15_000;
const PROBE_TIMEOUT_MS = 10_000;
const WAKE_MAX_MS = 90_000;
const WAKE_BASE_DELAY_MS = 4_000;
const WAKE_MAX_DELAY_MS = 6_000;

export function App() {
  const { workspace, isPrivate, resetToSandbox } = useWorkspace();
  const [route, setRoute] = useState<RouteState>(parseHash);
  const [mobileMenuOpen, setMobileMenuOpen] = useState<boolean>(false);
  const [connectOpen, setConnectOpen] = useState<boolean>(false);
  const [workspaceOpen, setWorkspaceOpen] = useState<boolean>(false);
  const [commandOpen, setCommandOpen] = useState<boolean>(false);
  const [guideOpen, setGuideOpen] = useState<boolean>(false);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [gatewayState, setGatewayState] = useState<GatewayState>("checking");
  const [statusError, setStatusError] = useState<string | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [gatewayOnlineTick, setGatewayOnlineTick] = useState<number>(0);

  // Shared Playground controls so ConnectModal always reflects active selection
  const [model, setModel] = useState<string>("gpt-4o");
  const [profile, setProfile] = useState<BifrostProfile>("balanced");
  const [resetSignal, setResetSignal] = useState<number>(0);

  const mountedRef = useRef<boolean>(false);
  const timerRef = useRef<number | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const wakeStartRef = useRef<number | null>(null);
  const wakeAttemptRef = useRef<number>(0);
  const gatewayStateRef = useRef<GatewayState>("checking");
  const isPrivateRef = useRef<boolean>(isPrivate);
  isPrivateRef.current = isPrivate;
  const authErrorRef = useRef<string | null>(authError);
  authErrorRef.current = authError;

  const clearScheduledProbe = useCallback(() => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const runProbe = useCallback(async () => {
    clearScheduledProbe();
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    const timeoutId = window.setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);

    try {
      const s = await getSystemStatus(controller.signal);
      window.clearTimeout(timeoutId);
      if (!mountedRef.current || abortRef.current !== controller) return;

      const wasRecovering =
        gatewayStateRef.current === "waking" || gatewayStateRef.current === "offline";
      wakeStartRef.current = null;
      wakeAttemptRef.current = 0;
      gatewayStateRef.current = "online";
      setStatus(s);
      setStatusError(null);
      setAuthError(null);
      setGatewayState("online");
      if (wasRecovering) {
        setGatewayOnlineTick((n) => n + 1);
      }

      if (document.visibilityState !== "hidden") {
        timerRef.current = window.setTimeout(() => {
          void runProbe();
        }, STATUS_POLL_MS);
      }
    } catch (err) {
      window.clearTimeout(timeoutId);
      if (!mountedRef.current || abortRef.current !== controller) return;

      if (err instanceof ApiError && err.status === 401 && isPrivateRef.current) {
        wakeStartRef.current = null;
        wakeAttemptRef.current = 0;
        gatewayStateRef.current = "online";
        setGatewayState("online");
        setStatusError(null);
        setAuthError("Workspace key revoked or invalid");
        return;
      }

      if (!isNetworkOrColdStartError(err)) {
        wakeStartRef.current = null;
        wakeAttemptRef.current = 0;
        gatewayStateRef.current = "offline";
        setGatewayState("offline");
        setStatusError(err instanceof Error ? err.message : "Gateway error");
        return;
      }

      if (wakeStartRef.current === null) {
        wakeStartRef.current = Date.now();
        wakeAttemptRef.current = 0;
      }
      const elapsed = Date.now() - wakeStartRef.current;

      if (elapsed >= WAKE_MAX_MS) {
        gatewayStateRef.current = "offline";
        setGatewayState("offline");
        setStatusError("Gateway did not respond after 90s.");
        return;
      }

      gatewayStateRef.current = "waking";
      setGatewayState("waking");
      setStatusError(null);

      const rawDelay = Math.min(
        WAKE_MAX_DELAY_MS,
        Math.round(WAKE_BASE_DELAY_MS * Math.pow(1.25, wakeAttemptRef.current))
      );
      const delay = Math.max(1_000, Math.min(rawDelay, WAKE_MAX_MS - elapsed));
      wakeAttemptRef.current += 1;
      if (document.visibilityState !== "hidden") {
        timerRef.current = window.setTimeout(() => {
          void runProbe();
        }, delay);
      }
    }
  }, [clearScheduledProbe]);

  const handleGatewayUnreachable = useCallback(() => {
    if (gatewayStateRef.current === "offline" || gatewayStateRef.current === "waking") return;
    const wasOnline = gatewayStateRef.current === "online";
    wakeStartRef.current = Date.now();
    wakeAttemptRef.current = 0;
    gatewayStateRef.current = "waking";
    setGatewayState("waking");
    setStatusError(null);
    if (wasOnline) {
      void runProbe();
    }
  }, [runProbe]);

  const handleRetryGateway = useCallback(() => {
    wakeStartRef.current = Date.now();
    wakeAttemptRef.current = 0;
    gatewayStateRef.current = "waking";
    setGatewayState("waking");
    setStatusError(null);
    setAuthError(null);
    void runProbe();
  }, [runProbe]);

  useEffect(() => {
    mountedRef.current = true;
    setAuthError(null);
    if (document.visibilityState !== "hidden") {
      void runProbe();
    }
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") {
        clearScheduledProbe();
      } else if (!authErrorRef.current && gatewayStateRef.current !== "offline") {
        void runProbe();
      }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      mountedRef.current = false;
      document.removeEventListener("visibilitychange", onVisibilityChange);
      clearScheduledProbe();
      abortRef.current?.abort();
    };
  }, [runProbe, clearScheduledProbe, workspace.tenantId, workspace.apiKey]);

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
    document.title = route.tab ? PAGE_TITLES[route.tab] : "Not Found · Bifrost";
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

  // Auto-offer contextual tab walkthrough once on first visit
  useEffect(() => {
    try {
      if (!window.localStorage.getItem("bifrost_tour_seen")) {
        const timer = window.setTimeout(() => {
          setGuideOpen(true);
        }, 600);
        return () => window.clearTimeout(timer);
      }
    } catch {
      // Ignore storage errors
    }
  }, []);

  const openTabGuide = useCallback(() => {
    setGuideOpen(true);
  }, []);

  const handleSelect = useCallback((tab: NavTab) => {
    setRoute({ tab, raw: tab });
    if (window.location.hash !== `#${tab}`) {
      window.history.pushState(null, "", `#${tab}`);
    }
  }, []);

  const handleClearChat = useCallback(() => {
    setResetSignal((n) => n + 1);
    handleSelect("playground");
  }, [handleSelect]);

  const viewKey = route.tab ?? `404-${route.raw}`;

  return (
    <div className="flex min-h-screen bg-canvas text-ink">
      <SplashIntro />
      <Sidebar
        activeTab={route.tab}
        onSelect={handleSelect}
        status={status}
        gatewayState={gatewayState}
        statusError={statusError}
        authError={authError}
        onRetryGateway={handleRetryGateway}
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
        gatewayState={gatewayState}
        statusError={statusError}
        authError={authError}
        onRetryGateway={handleRetryGateway}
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
              className="flex items-center gap-2.5 rounded focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
            >
              <img
                src="/logo.png"
                alt="Bifrost"
                className="h-8 w-8 shrink-0 rounded-lg object-contain ring-1 ring-zinc-900/10 dark:ring-white/15"
              />
              <span className="text-sm font-semibold tracking-tight text-ink">Bifrost</span>
            </button>
          </div>
          <div className="flex items-center gap-2">
            {route.tab !== "playground" && gatewayState === "waking" ? (
              <span className="inline-flex items-center gap-1 font-mono text-[10px] font-medium text-amber-600 dark:text-amber-400">
                <Loader2 className="h-3 w-3 animate-spin" />
                WAKING
              </span>
            ) : route.tab !== "playground" && gatewayState === "offline" ? (
              <span className="inline-flex items-center gap-1 font-mono text-[10px] font-medium text-rose-600 dark:text-rose-400">
                <span className="h-1.5 w-1.5 rounded-full bg-rose-500" />
                OFFLINE
              </span>
            ) : (
              status &&
              route.tab !== "playground" && (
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
              )
            )}
            <ThemeToggle compact />
          </div>
        </header>

        <main className="min-w-0 flex-1">
          {authError && (
            <div
              role="alert"
              className="flex flex-wrap items-center justify-between gap-3 border-b border-amber-500/30 bg-amber-500/10 px-5 py-2.5 text-xs text-amber-800 dark:text-amber-300 lg:px-7"
            >
              <span className="font-mono">{authError}</span>
              <div className="flex shrink-0 items-center gap-2">
                <button
                  type="button"
                  onClick={() => setWorkspaceOpen(true)}
                  className="btn-secondary py-1 text-xs"
                >
                  Reconnect
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setAuthError(null);
                    resetToSandbox();
                  }}
                  className="btn-primary py-1 text-xs"
                >
                  Switch to Sandbox
                </button>
              </div>
            </div>
          )}
          {/* Keep Playground mounted across tab switches so thread, SSE stream, and BYOK key survive */}
          <div className={route.tab === "playground" ? "block min-w-0 animate-page-in" : "hidden"}>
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
            <div key={viewKey} className="min-w-0 animate-page-in">
              <Suspense fallback={<PageFallback />}>
                {route.tab === "overview" && (
                  <OverviewPage
                    key={`overview-${workspace.tenantId}`}
                    status={status}
                    gatewayState={gatewayState}
                    statusError={statusError}
                    gatewayOnlineTick={gatewayOnlineTick}
                    onGatewayUnreachable={handleGatewayUnreachable}
                    onRetryGateway={handleRetryGateway}
                    onOpenPlayground={() => handleSelect("playground")}
                    onOpenGuide={openTabGuide}
                  />
                )}
                {route.tab === "traces" && (
                  <TracesPage
                    key={`traces-${workspace.tenantId}`}
                    gatewayState={gatewayState}
                    statusError={statusError}
                    gatewayOnlineTick={gatewayOnlineTick}
                    onGatewayUnreachable={handleGatewayUnreachable}
                    onRetryGateway={handleRetryGateway}
                    onOpenGuide={openTabGuide}
                  />
                )}
                {route.tab === "keys" && (
                  <KeysPage
                    key={`keys-${workspace.tenantId}`}
                    gatewayState={gatewayState}
                    statusError={statusError}
                    gatewayOnlineTick={gatewayOnlineTick}
                    onGatewayUnreachable={handleGatewayUnreachable}
                    onRetryGateway={handleRetryGateway}
                    onOpenGuide={openTabGuide}
                  />
                )}
                {route.tab === null && (
                  <NotFoundPage route={route.raw} onGoHome={() => handleSelect("overview")} />
                )}
              </Suspense>
            </div>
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
        onClose={() => setGuideOpen(false)}
      />
    </div>
  );
}

export default App;
