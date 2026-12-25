import type React from "react";
import { useEffect, useRef } from "react";

export interface UseDrawerFocusOptions {
  /** Whether the drawer is currently open. */
  open: boolean;
  /** Ref to the drawer container element (should have tabIndex={-1}). */
  containerRef: React.RefObject<HTMLElement | null>;
  /** Optional ref to a specific element inside the drawer to focus on open. */
  initialFocusRef?: React.RefObject<HTMLElement | null>;
  /** Optional explicit trigger ref to restore focus to when closing. */
  returnFocusRef?: React.RefObject<HTMLElement | null>;
  /** Optional fallback element ref if both returnFocusRef and captured trigger are disconnected. */
  fallbackFocusRef?: React.RefObject<HTMLElement | null>;
}

/**
 * Manages focus placement on drawer open and focus restoration on drawer close
 * (WCAG 2.2 SC 2.4.3, G59, avoiding F85).
 *
 * Focus only moves into the drawer when transitioning from closed to open so
 * switching content inside an already-open drawer does not steal user focus.
 */
export function useDrawerFocus({
  open,
  containerRef,
  initialFocusRef,
  returnFocusRef,
  fallbackFocusRef,
}: UseDrawerFocusOptions): void {
  const wasOpenRef = useRef(false);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    const wasOpen = wasOpenRef.current;
    wasOpenRef.current = open;

    if (!wasOpen && open) {
      const active = document.activeElement;
      if (
        active instanceof HTMLElement &&
        active !== document.body &&
        !containerRef.current?.contains(active)
      ) {
        previousFocusRef.current = active;
      } else {
        previousFocusRef.current = null;
      }

      const target = initialFocusRef?.current ?? containerRef.current;
      if (target?.isConnected) {
        target.focus({ preventScroll: true });
      }
      return;
    }

    if (wasOpen && !open) {
      const captured = previousFocusRef.current;
      previousFocusRef.current = null;

      queueMicrotask(() => {
        const active = document.activeElement;
        if (
          active instanceof HTMLElement &&
          active !== document.body &&
          active !== document.documentElement &&
          active.isConnected &&
          !containerRef.current?.contains(active)
        ) {
          return;
        }
        const candidates = [returnFocusRef?.current, captured, fallbackFocusRef?.current];
        for (const el of candidates) {
          if (el?.isConnected) {
            el.focus({ preventScroll: true });
            return;
          }
        }
      });
    }
  }, [open, containerRef, initialFocusRef, returnFocusRef, fallbackFocusRef]);
}
