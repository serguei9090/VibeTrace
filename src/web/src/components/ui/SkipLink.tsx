import type React from "react";
import { useCallback } from "react";

export interface SkipLinkProps {
  /** Target element id (without leading #). Defaults to "main-content". */
  targetId?: string;
  /** Visible link label when focused. Defaults to "Skip to main content". */
  label?: string;
  /** Optional additional class names. */
  className?: string;
}

/**
 * Keyboard bypass-block link (WCAG 2.2 SC 2.4.1, Advisory C6 & H97).
 * Visually hidden until focused via `.sr-only-focusable`, then moves focus
 * directly to the active workspace `<main>` landmark.
 */
export function SkipLink({
  targetId = "main-content",
  label = "Skip to main content",
  className,
}: SkipLinkProps) {
  const handleClick = useCallback(
    (e: React.MouseEvent<HTMLAnchorElement>) => {
      const target = document.getElementById(targetId);
      if (!target) return;
      e.preventDefault();
      target.focus({ preventScroll: false });
      if (typeof target.scrollIntoView === "function") {
        target.scrollIntoView({ block: "start" });
      }
    },
    [targetId]
  );

  const classes = className
    ? `sr-only-focusable vibe-skip-link ${className}`
    : "sr-only-focusable vibe-skip-link";

  return (
    <a href={`#${targetId}`} className={classes} onClick={handleClick}>
      {label}
    </a>
  );
}
