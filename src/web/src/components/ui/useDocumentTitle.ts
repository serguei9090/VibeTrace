import { useEffect, useRef } from "react";

/**
 * Synchronizes `document.title` with the active view and restores the prior
 * title when the component unmounts (WCAG 2.2 SC 2.4.2).
 */
export function useDocumentTitle(title: string, restoreOnUnmount = true): void {
  const previousTitleRef = useRef<string | null>(null);

  useEffect(() => {
    if (typeof document === "undefined") {
      return;
    }
    if (previousTitleRef.current === null) {
      previousTitleRef.current = document.title;
    }
    document.title = title;
  }, [title]);

  useEffect(() => {
    return () => {
      if (
        restoreOnUnmount &&
        typeof document !== "undefined" &&
        previousTitleRef.current !== null
      ) {
        document.title = previousTitleRef.current;
      }
    };
  }, [restoreOnUnmount]);
}
