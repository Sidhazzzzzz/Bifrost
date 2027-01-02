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
import { useFocusTrap } from "../lib/useFocusTrap";
import { useToast } from "./Toast";
import { Switch } from "./ui/Switch";

interface WorkspaceModalProps {
  open: boolean;
  onClose: () => void;
}

export function WorkspaceModal({ open, onClose }: WorkspaceModalProps) {
  const { workspace, isPrivate, setWorkspace, resetToSandbox } = useWorkspace();
  const { toast } = useToast();

  const [step, setStep] = useState<"form" | "reveal" | "confirm-reset" | "confirm-overwrite">(
    "form"
  );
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
  const dialogRef = useRef<HTMLDivElement | null>(null);

  useFocusTrap(dialogRef, open);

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
        if (creating) return;
        if (step === "confirm-reset" || step === "confirm-overwrite") {
          setStep("form");
        } else {
          onClose();
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, step, creating, onClose]);

  const executeWorkspaceAction = async () => {
    if (mode === "existing") {
      const key = existingKey.trim();
      const label = existingLabel.trim() || "Private Workspace";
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
        setStep("form");
        toast(msg, "error");
      } finally {
        if (verifySeqRef.current === seq) {
          setCreating(false);
        }
      }
      return;
    }

    const cleaned = name.trim();
    const seq = ++verifySeqRef.current;
    setCreating(true);
    setError(null);
    try {
      const ws = await createWorkspace(cleaned);
      if (verifySeqRef.current !== seq) return;
      setCreated(ws);
      setWorkspace(
        { tenantId: ws.tenant_id, name: ws.name, apiKey: ws.api_key },
        persistLocal
      );
      setStep("reveal");
      toast(`Switched to private workspace "${ws.name}"`, "success");
    } catch (err) {
      if (verifySeqRef.current !== seq) return;
      const msg = err instanceof Error ? err.message : "Failed to create workspace";
      setError(msg);
      setStep("form");
      toast(msg, "error");
    } finally {
      if (verifySeqRef.current === seq) {
        setCreating(false);
      }
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (mode === "existing") {
      const key = existingKey.trim();
      if (!isValidWorkspaceKey(key)) {
        setError("Invalid key format. Expected bf_live_<8 hex>_<32 hex>.");
        return;
      }
    } else if (!name.trim()) {
      setError("Enter a workspace name.");
      return;
    }

    if (isPrivate) {
      setError(null);
      setStep("confirm-overwrite");
      return;
    }
    await executeWorkspaceAction();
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

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div
        onClick={() => {
          if (creating) return;
          if (step === "form") onClose();
          else if (step === "confirm-reset" || step === "confirm-overwrite") setStep("form");
        }}
        className="animate-backdrop-in absolute inset-0 bg-black/55 backdrop-blur-[2px]"
      />

      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="workspace-modal-title"
        className="animate-modal-in relative w-full max-w-md overflow-hidden rounded-xl border border-hairline-strong bg-surface shadow-2xl shadow-black/25 dark:shadow-black/60"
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
                      disabled={creating}
                      onClick={() => {
                        if (!creating) onClose();
                      }}
                      aria-label="Close workspace modal"
                      className="rounded p-1 text-ink-faint transition-colors hover:bg-subtle hover:text-ink disabled:cursor-not-allowed disabled:opacity-40"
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
                      <label className="block">
                        <span className="mb-1.5 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
                          Workspace Name
                        </span>
                        <input
                          type="text"
                          maxLength={80}
                          value={name}
                          onChange={(e) => setName(e.target.value)}
                          placeholder="e.g. Acme Staging"
                          className="input-field w-full"
                          required
                          autoFocus
                        />
                      </label>
                    ) : (
                      <div className="space-y-3">
                        <label className="block">
                          <span className="mb-1.5 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
                            Workspace Key
                          </span>
                          <input
                            type="password"
                            autoComplete="off"
                            value={existingKey}
                            onChange={(e) => setExistingKey(e.target.value)}
                            placeholder="bf_live_..."
                            className="input-field w-full font-mono text-[13px]"
                            required
                            autoFocus
                          />
                        </label>
                        <label className="block">
                          <span className="mb-1.5 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
                            Label (optional)
                          </span>
                          <input
                            type="text"
                            maxLength={80}
                            value={existingLabel}
                            onChange={(e) => setExistingLabel(e.target.value)}
                            placeholder="e.g. Acme Staging"
                            className="input-field w-full"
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
                    <button
                      type="button"
                      disabled={creating}
                      onClick={() => {
                        if (!creating) onClose();
                      }}
                      className="btn-secondary"
                    >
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
              ) : step === "confirm-overwrite" ? (
                <motion.div
                  key="ws-confirm-overwrite"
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
                      Replace active workspace key?
                    </h2>
                    <p className="mt-0.5 text-xs text-ink-muted">
                      Active workspace: <span className="font-mono text-ink">{workspace.name}</span>
                    </p>
                  </div>

                  <div className="space-y-3 px-5 py-5">
                    <div className="flex items-start gap-2 rounded-md border border-amber-500/35 bg-amber-500/10 px-3 py-2.5 text-[11px] leading-relaxed text-amber-700 dark:text-amber-300">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>
                        {mode === "create"
                          ? "Creating a new workspace"
                          : "Connecting another workspace"}{" "}
                        will overwrite the <code className="font-mono">bf_live_*</code> key
                        currently stored in this browser. Make sure you have saved it elsewhere
                        first.
                      </span>
                    </div>
                  </div>

                  <div className="flex items-center justify-end gap-2 border-t border-hairline bg-canvas/50 px-5 py-3">
                    <button
                      type="button"
                      disabled={creating}
                      onClick={() => setStep("form")}
                      className="btn-secondary"
                    >
                      Cancel
                    </button>
                    <motion.button
                      type="button"
                      whileTap={{ scale: 0.97 }}
                      disabled={creating}
                      onClick={() => void executeWorkspaceAction()}
                      className="btn-primary"
                    >
                      {creating && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                      {creating
                        ? mode === "create"
                          ? "Creating…"
                          : "Verifying…"
                        : mode === "create"
                          ? "Overwrite & Create"
                          : "Overwrite & Connect"}
                    </motion.button>
                  </div>
                </motion.div>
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
      </div>
    </div>
  );
}
