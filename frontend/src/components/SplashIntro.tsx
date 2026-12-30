import { useEffect, useState } from "react";
import { AnimatePresence, motion } from "motion/react";

const STORAGE_KEY = "bifrost_intro_seen";
const EASE = [0.16, 1, 0.3, 1] as const;

function shouldSkipIntro(): boolean {
  if (typeof window === "undefined") return true;
  try {
    if (window.sessionStorage.getItem(STORAGE_KEY)) return true;
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) return true;
  } catch {
    return true;
  }
  return false;
}

export function SplashIntro() {
  const [skip] = useState<boolean>(shouldSkipIntro);
  const [visible, setVisible] = useState<boolean>(() => !skip);
  const [unmounted, setUnmounted] = useState<boolean>(() => skip);

  useEffect(() => {
    if (skip) return;

    const timer = window.setTimeout(() => {
      try {
        window.sessionStorage.setItem(STORAGE_KEY, "1");
      } catch {
        // Ignore storage errors
      }
      setVisible(false);
    }, 1550);

    return () => window.clearTimeout(timer);
  }, [skip]);

  if (unmounted) return null;

  return (
    <AnimatePresence onExitComplete={() => setUnmounted(true)}>
      {visible && (
        <motion.div
          key="bifrost-splash"
          aria-hidden="true"
          initial={{ opacity: 1 }}
          exit={{ opacity: 0, scale: 1.02 }}
          transition={{ duration: 0.3, ease: EASE }}
          className="pointer-events-none fixed inset-0 z-[70] flex items-center justify-center bg-canvas text-ink"
        >
          <motion.svg
            width="120"
            height="120"
            viewBox="12 8 40 48"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            initial={{ opacity: 0, scale: 0.94 }}
            animate={{ opacity: 1, scale: 1 }}
            transition={{ duration: 0.25, ease: EASE }}
          >
            {/* Top currency ticks */}
            <motion.path
              d="M 25.5 14 L 25.5 9.5"
              stroke="currentColor"
              strokeWidth="3.2"
              strokeLinecap="butt"
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: 0.45, delay: 0.35, ease: EASE }}
            />
            <motion.path
              d="M 31.5 14 L 31.5 9.5"
              stroke="currentColor"
              strokeWidth="3.2"
              strokeLinecap="butt"
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: 0.45, delay: 0.35, ease: EASE }}
            />

            {/* Bottom currency ticks */}
            <motion.path
              d="M 25.5 50 L 25.5 54.5"
              stroke="currentColor"
              strokeWidth="3.2"
              strokeLinecap="butt"
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: 0.45, delay: 0.35, ease: EASE }}
            />
            <motion.path
              d="M 31.5 50 L 31.5 54.5"
              stroke="currentColor"
              strokeWidth="3.2"
              strokeLinecap="butt"
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: 0.45, delay: 0.35, ease: EASE }}
            />

            {/* Geometric B — upper bowl */}
            <motion.path
              d="M 21 26.5 L 21 15 L 35.5 15 A 5.75 5.75 0 0 1 35.5 26.5 L 31 26.5"
              stroke="currentColor"
              strokeWidth="3.6"
              strokeLinecap="square"
              strokeLinejoin="round"
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: 0.85, ease: EASE }}
            />

            {/* Geometric B — lower bowl */}
            <motion.path
              d="M 21 37.5 L 21 49 L 37 49 A 5.75 5.75 0 0 0 37 37.5 L 31 37.5"
              stroke="currentColor"
              strokeWidth="3.6"
              strokeLinecap="square"
              strokeLinejoin="round"
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: 0.85, ease: EASE }}
            />

            {/* Center emerald routing arrow */}
            <motion.path
              d="M 19.2 32 L 35.2 32"
              stroke="#10B981"
              strokeWidth="3.2"
              strokeLinecap="butt"
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: 0.28, delay: 0.65, ease: EASE }}
            />
            <motion.path
              d="M 32 29 L 36 32 L 32 35"
              stroke="#10B981"
              strokeWidth="3"
              strokeLinecap="round"
              strokeLinejoin="round"
              initial={{ pathLength: 0 }}
              animate={{ pathLength: 1 }}
              transition={{ duration: 0.17, delay: 0.93, ease: EASE }}
            />
          </motion.svg>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
