import { useEffect, useRef } from "react";
import {
  Activity,
  ExternalLink,
  HelpCircle,
  KeyRound,
  LayoutDashboard,
  Loader2,
  Lock,
  Plus,
  RefreshCw,
  Search,
  Terminal,
  TerminalSquare,
  X,
} from "lucide-react";
import { motion } from "motion/react";
import { formatShortcut, isTouchDevice } from "../lib/platform";
import type { GatewayState, SystemStatus } from "../lib/api";
import { useWorkspace } from "../lib/workspace";
import { ThemeToggle } from "./ThemeToggle";

export type NavTab = "overview" | "playground" | "traces" | "keys";

interface SidebarProps {
  activeTab: NavTab | null;
  onSelect: (tab: NavTab) => void;
  status: SystemStatus | null;
  gatewayState: GatewayState;
  statusError: string | null;
  authError?: string | null;
  onRetryGateway: () => void;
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

export function BifrostMark({ className = "h-6 w-6 rounded-md object-contain" }: { className?: string }) {
  return <img src="/logo.png" alt="Bifrost" className={className} />;
}

function SidebarContent({
  activeTab,
  onSelect,
  status,
  gatewayState,
  statusError,
  authError,
  onRetryGateway,
  onOpenConnect,
  onOpenGuide,
  onOpenWorkspace,
  onOpenCommand,
  scope,
  onClose,
}: SidebarProps & { scope: "desktop" | "mobile"; onClose?: () => void }) {
  const { workspace, isPrivate } = useWorkspace();
  const showShortcuts = !isTouchDevice();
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
          className="flex items-center gap-2.5 rounded-sm text-left transition-opacity hover:opacity-85 focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
        >
          <img
            src="/logo.png"
            alt="Bifrost"
            className="h-8 w-8 shrink-0 rounded-lg object-contain ring-1 ring-zinc-900/10 dark:ring-white/15"
          />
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
          className="mb-3 flex w-full items-center justify-between rounded-md border border-hairline bg-canvas px-2.5 py-1.5 font-mono text-[11px] text-ink-faint transition-all duration-150 ease-out hover:border-hairline-strong hover:text-ink-muted active:scale-[0.98] focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
        >
          <span className="inline-flex items-center gap-1.5">
            <Search className="h-3 w-3" />
            Search…
          </span>
          {showShortcuts && (
            <kbd className="kbd-cap hidden text-[9.5px] sm:inline-flex">
              {formatShortcut("K")}
            </kbd>
          )}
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
              className={`group relative flex w-full items-center gap-2.5 rounded-md px-3 py-1.5 text-left text-[13px] font-medium transition-all duration-150 ease-out active:scale-[0.98] focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong ${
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
            {authError ? (
              <span className="inline-flex items-center gap-1.5 font-mono text-[10px] font-medium text-amber-600 dark:text-amber-400">
                <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                KEY INVALID
              </span>
            ) : gatewayState === "waking" ? (
              <span className="inline-flex items-center gap-1.5 font-mono text-[10px] font-medium text-amber-600 dark:text-amber-400">
                <Loader2 className="h-3 w-3 animate-spin" />
                WAKING
              </span>
            ) : gatewayState === "offline" ? (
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

          {authError ? (
            <p className="font-mono text-[10px] leading-snug text-amber-700 dark:text-amber-300/90">
              {authError}
            </p>
          ) : gatewayState === "waking" ? (
            <p className="font-mono text-[10px] leading-snug text-amber-700 dark:text-amber-300/90">
              Waking up gateway (~50s)…
            </p>
          ) : gatewayState === "offline" ? (
            <div className="space-y-1.5">
              <p className="font-mono text-[10px] leading-snug text-rose-600 dark:text-rose-400">
                {statusError ?? "Gateway unreachable."}
              </p>
              <button
                type="button"
                onClick={onRetryGateway}
                className="inline-flex items-center gap-1 font-mono text-[10px] font-medium text-ink transition-colors hover:text-ink-muted focus:outline-none focus-visible:underline"
              >
                <RefreshCw className="h-2.5 w-2.5" />
                Retry now
              </button>
            </div>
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

        <a
          href="https://github.com/Sidhazzzzzz/Bifrost"
          target="_blank"
          rel="noopener noreferrer"
          className="flex w-full items-center justify-between gap-2 rounded-md border border-hairline bg-canvas px-2.5 py-1.5 font-mono text-[10.5px] font-medium text-ink-muted transition-colors hover:border-hairline-strong hover:text-ink focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
        >
          <span>Self-Host · GitHub</span>
          <ExternalLink className="h-3 w-3 shrink-0 text-ink-faint" />
        </a>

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
  const drawerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const el = drawerRef.current;
    if (!el) return;
    if (open) {
      el.removeAttribute("inert");
    } else {
      el.setAttribute("inert", "");
    }
  }, [open]);

  return (
    <div
      ref={drawerRef}
      className={`fixed inset-0 z-50 lg:hidden ${open ? "pointer-events-auto" : "pointer-events-none"}`}
      aria-hidden={!open}
    >
      <div
        onClick={onClose}
        className={`absolute inset-0 bg-black/50 backdrop-blur-[2px] transition-opacity duration-200 ease-out ${
          open ? "opacity-100" : "opacity-0"
        }`}
      />
      <aside
        className={`absolute inset-y-0 left-0 w-64 max-w-[82vw] border-r border-hairline bg-surface transition-transform duration-200 ease-out ${
          open ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <SidebarContent {...props} scope="mobile" onClose={onClose} />
      </aside>
    </div>
  );
}
