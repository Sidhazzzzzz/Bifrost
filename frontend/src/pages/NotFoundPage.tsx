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
