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
