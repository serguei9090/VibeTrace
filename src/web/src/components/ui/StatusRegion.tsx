import type React from "react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

export type StatusPoliteness = "polite" | "assertive";

export interface StatusRegionProps extends React.HTMLAttributes<HTMLElement> {
  /**
   * Live-region politeness level.
   * - "polite" maps to role="status" + aria-live="polite" (WCAG 2.2 ARIA22).
   * - "assertive" maps to role="alert" + aria-live="assertive" (WCAG 2.2 ARIA19).
   */
  politeness?: StatusPoliteness;
  /** Element tag to render (defaults to "div"). */
  as?: "div" | "span";
  /** Whether assistive technology should announce the entire region on updates (default true). */
  atomic?: boolean;
  /** Visually hide the region using the .sr-only utility class while keeping it in the DOM. */
  visuallyHidden?: boolean;
  children?: React.ReactNode;
}

export function StatusRegion({
  politeness = "polite",
  as = "div",
  atomic = true,
  visuallyHidden = false,
  className,
  children,
  ...rest
}: StatusRegionProps) {
  const role = politeness === "assertive" ? "alert" : "status";
  const combinedClassName = [visuallyHidden ? "sr-only" : "", className ?? ""]
    .filter(Boolean)
    .join(" ");

  if (as === "span") {
    return (
      <span
        {...rest}
        role={role}
        aria-live={politeness}
        aria-atomic={atomic}
        className={combinedClassName || undefined}
      >
        {children}
      </span>
    );
  }

  return (
    <div
      {...rest}
      role={role}
      aria-live={politeness}
      aria-atomic={atomic}
      className={combinedClassName || undefined}
    >
      {children}
    </div>
  );
}

export interface AnnounceOptions {
  /** Politeness channel to target (default "polite"). */
  politeness?: StatusPoliteness;
  /** Optional debounce delay in milliseconds (e.g. 300-500ms for rapid filter counts). */
  debounceMs?: number;
}

export interface AnnouncerContextValue {
  announce: (message: string, options?: AnnounceOptions) => void;
  clear: (politeness?: StatusPoliteness) => void;
}

const noopAnnouncer: AnnouncerContextValue = {
  announce: () => {},
  clear: () => {},
};

const AnnouncerContext = createContext<AnnouncerContextValue>(noopAnnouncer);

export interface LiveAnnouncerProviderProps {
  children: React.ReactNode;
}

const REANNOUNCE_DELAY_MS = 20;

export function LiveAnnouncerProvider({ children }: LiveAnnouncerProviderProps) {
  const [politeMessage, setPoliteMessage] = useState("");
  const [assertiveMessage, setAssertiveMessage] = useState("");

  const currentMessagesRef = useRef<Record<StatusPoliteness, string>>({
    polite: "",
    assertive: "",
  });
  const debounceTimersRef = useRef<Record<StatusPoliteness, ReturnType<typeof setTimeout> | null>>({
    polite: null,
    assertive: null,
  });
  const reannounceTimersRef = useRef<
    Record<StatusPoliteness, ReturnType<typeof setTimeout> | null>
  >({
    polite: null,
    assertive: null,
  });

  const cancelChannelTimers = useCallback((channel: StatusPoliteness) => {
    const debounceTimer = debounceTimersRef.current[channel];
    if (debounceTimer !== null) {
      clearTimeout(debounceTimer);
      debounceTimersRef.current[channel] = null;
    }
    const reannounceTimer = reannounceTimersRef.current[channel];
    if (reannounceTimer !== null) {
      clearTimeout(reannounceTimer);
      reannounceTimersRef.current[channel] = null;
    }
  }, []);

  const setChannelMessage = useCallback((channel: StatusPoliteness, value: string) => {
    currentMessagesRef.current[channel] = value;
    if (channel === "assertive") {
      setAssertiveMessage(value);
    } else {
      setPoliteMessage(value);
    }
  }, []);

  const commitAnnouncement = useCallback(
    (channel: StatusPoliteness, message: string) => {
      const reannounceTimer = reannounceTimersRef.current[channel];
      if (reannounceTimer !== null) {
        clearTimeout(reannounceTimer);
        reannounceTimersRef.current[channel] = null;
      }

      if (currentMessagesRef.current[channel] === message) {
        setChannelMessage(channel, "");
        reannounceTimersRef.current[channel] = setTimeout(() => {
          reannounceTimersRef.current[channel] = null;
          setChannelMessage(channel, message);
        }, REANNOUNCE_DELAY_MS);
        return;
      }

      setChannelMessage(channel, message);
    },
    [setChannelMessage]
  );

  const clear = useCallback(
    (politeness?: StatusPoliteness) => {
      if (politeness) {
        cancelChannelTimers(politeness);
        setChannelMessage(politeness, "");
        return;
      }
      cancelChannelTimers("polite");
      cancelChannelTimers("assertive");
      setChannelMessage("polite", "");
      setChannelMessage("assertive", "");
    },
    [cancelChannelTimers, setChannelMessage]
  );

  const announce = useCallback(
    (message: string, options?: AnnounceOptions) => {
      const trimmed = message.trim();
      const channel: StatusPoliteness = options?.politeness ?? "polite";
      const debounceMs = options?.debounceMs ?? 0;

      cancelChannelTimers(channel);

      if (!trimmed) {
        setChannelMessage(channel, "");
        return;
      }

      if (debounceMs > 0) {
        debounceTimersRef.current[channel] = setTimeout(() => {
          debounceTimersRef.current[channel] = null;
          commitAnnouncement(channel, trimmed);
        }, debounceMs);
        return;
      }

      commitAnnouncement(channel, trimmed);
    },
    [cancelChannelTimers, commitAnnouncement, setChannelMessage]
  );

  useEffect(() => {
    return () => {
      cancelChannelTimers("polite");
      cancelChannelTimers("assertive");
    };
  }, [cancelChannelTimers]);

  const contextValue = useMemo<AnnouncerContextValue>(
    () => ({ announce, clear }),
    [announce, clear]
  );

  return (
    <AnnouncerContext.Provider value={contextValue}>
      {children}
      <StatusRegion politeness="polite" visuallyHidden data-announcer="polite">
        {politeMessage}
      </StatusRegion>
      <StatusRegion politeness="assertive" visuallyHidden data-announcer="assertive">
        {assertiveMessage}
      </StatusRegion>
    </AnnouncerContext.Provider>
  );
}

export function useAnnouncer(): AnnouncerContextValue {
  return useContext(AnnouncerContext);
}
