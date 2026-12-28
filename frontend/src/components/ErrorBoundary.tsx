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
