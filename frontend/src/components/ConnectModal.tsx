import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Check, Copy, KeyRound, Terminal, X } from "lucide-react";
import { motion } from "motion/react";
import { API_BASE_URL, type BifrostProfile } from "../lib/api";
import { useFocusTrap } from "../lib/useFocusTrap";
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
    default_headers={
        "X-Bifrost-Profile": "${profile}",
        # Optional: uncomment for Live BYOK mode (otherwise Sandbox mock)
        # "X-Provider-Key": "sk-your-provider-key",
    },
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
  defaultHeaders: {
    "X-Bifrost-Profile": "${profile}",
    // Optional: uncomment for Live BYOK mode (otherwise Sandbox mock)
    // "X-Provider-Key": "sk-your-provider-key",
  },
});

const completion = await client.chat.completions.create({
  model: "${model}",
  messages: [{ role: "user", content: "Explain Raft consensus concisely." }],
});

console.log(completion.choices[0].message.content);`,
    curl: `# Optional for Live BYOK, add: -H "X-Provider-Key: sk-your-provider-key"
curl -N ${baseUrl}/chat/completions \\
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
    default_headers={
        "X-Bifrost-Profile": "${profile}",
        # Optional: "X-Provider-Key": "sk-your-provider-key",
    },
)

# CrewAI (OpenAI-compatible LLM)
from crewai import LLM

crew_llm = LLM(
    model="openai/${model}",
    base_url="${baseUrl}",
    api_key="bf_live_YOUR_VIRTUAL_KEY",
    extra_headers={
        "X-Bifrost-Profile": "${profile}",
        # Optional: "X-Provider-Key": "sk-your-provider-key",
    },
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
  const dialogRef = useRef<HTMLDivElement | null>(null);
  useFocusTrap(dialogRef, open);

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

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4"
      role="dialog"
      aria-modal="true"
      aria-label="Connect SDK and AI Agents"
    >
      <div
        onClick={onClose}
        className="animate-backdrop-in absolute inset-0 bg-black/55 backdrop-blur-[2px]"
      />

      <div
        ref={dialogRef}
        className="animate-modal-in relative z-10 w-full max-w-2xl overflow-hidden rounded-xl border border-hairline-strong bg-surface shadow-2xl shadow-black/30"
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
                className="absolute right-7 top-7 inline-flex items-center gap-1 rounded-md border border-hairline bg-surface px-2.5 py-1 font-mono text-[10.5px] font-medium text-ink-muted shadow-sm transition-all duration-150 hover:border-hairline-strong hover:text-ink active:scale-[0.98] focus:outline-none focus-visible:ring-1 focus-visible:ring-hairline-strong"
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
      </div>
    </div>
  );
}
