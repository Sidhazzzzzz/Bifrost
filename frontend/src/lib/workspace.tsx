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
