import axios from "axios";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type AnnouncerContextValue, type StatusPoliteness, useAnnouncer } from "./StatusRegion";

export const DEFAULT_COPY_RESET_MS = 1500;
export const DEFAULT_FILTER_DEBOUNCE_MS = 350;

/**
 * Extracts a concise, user-facing error message from an Axios error,
 * standard Error instance, or raw string.
 */
export function extractErrorMessage(
  error: unknown,
  fallback = "An unexpected error occurred."
): string {
  if (axios.isAxiosError(error)) {
    const data = error.response?.data;
    if (typeof data === "object" && data !== null) {
      if ("detail" in data && typeof (data as { detail?: unknown }).detail === "string") {
        const detail = (data as { detail: string }).detail.trim();
        if (detail) return detail;
      }
      if ("message" in data && typeof (data as { message?: unknown }).message === "string") {
        const message = (data as { message: string }).message.trim();
        if (message) return message;
      }
    } else if (typeof data === "string" && data.trim()) {
      return data.trim();
    }
    if (error.message?.trim()) {
      return error.message.trim();
    }
  }

  if (error instanceof Error && error.message.trim()) {
    return error.message.trim();
  }

  if (typeof error === "string" && error.trim()) {
    return error.trim();
  }

  return fallback;
}

export interface RunActionOptions<T> {
  /** Optional polite message announced immediately before the async action starts. */
  pending?: string;
  /** Optional polite message (or builder) announced when the async action resolves. */
  success?: string | ((result: T) => string | null | undefined);
  /**
   * Optional assertive message (or builder) announced when the async action rejects.
   * Defaults to the extracted error message when `announceError` is true.
   */
  error?: string | ((err: unknown, extractedMessage: string) => string | null | undefined);
  /**
   * Whether to announce errors via the global assertive announcer (default `true`).
   * Set to `false` when the caller surfaces the error in an inline persistent `StatusRegion`
   * to avoid duplicate screen reader announcements.
   */
  announceError?: boolean;
  /** Fallback string used when error details cannot be extracted. */
  errorFallback?: string;
  /** Optional callback invoked when the async action resolves. */
  onSuccess?: (result: T) => void;
  /** Optional callback invoked when the async action rejects. */
  onError?: (err: unknown, message: string) => void;
  /** Whether to rethrow caught errors after announcing / invoking `onError` (default `false`). */
  rethrow?: boolean;
}

export interface CopyTextOptions {
  /** Optional identifier for tracking temporary copied state across multiple items. */
  key?: string;
  /** Polite announcement spoken when clipboard write succeeds. */
  successMessage: string;
  /** Assertive announcement spoken when clipboard write fails or is unavailable. */
  errorMessage?: string | ((err: unknown, extractedMessage: string) => string);
  /** Duration in milliseconds before clearing temporary copied state (default 1500ms). */
  resetDelayMs?: number;
  /** Optional callback invoked when clipboard write fails. */
  onError?: (err: unknown, message: string) => void;
}

export interface UseActionFeedbackResult {
  announce: AnnouncerContextValue["announce"];
  clear: AnnouncerContextValue["clear"];
  announcePolite: (message: string, debounceMs?: number) => void;
  announceAssertive: (message: string) => void;
  runAction: <T>(action: () => Promise<T>, options?: RunActionOptions<T>) => Promise<T | undefined>;
  copyText: (text: string, options: CopyTextOptions) => Promise<boolean>;
  copiedKey: string | null;
  isCopied: (key?: string) => boolean;
  clearCopied: () => void;
}

export interface UseFilterAnnouncementOptions {
  /** Debounce delay in milliseconds (default 350ms). */
  debounceMs?: number;
  /** When false, suppresses announcements (default true). */
  enabled?: boolean;
  /**
   * Optional key representing the active filter inputs. When provided, announcements
   * fire only when `changeKey` changes after initial mount.
   */
  changeKey?: string;
}

/**
 * Pure async action runner built on top of an announcer callback.
 * Exported for unit testing and shared by `useActionFeedback`.
 */
export async function executeFeedbackAction<T>(
  announce: AnnouncerContextValue["announce"],
  action: () => Promise<T>,
  options: RunActionOptions<T> = {}
): Promise<T | undefined> {
  const {
    pending,
    success,
    error,
    announceError = true,
    errorFallback = "Action failed. Please try again.",
    onSuccess,
    onError,
    rethrow = false,
  } = options;

  if (pending?.trim()) {
    announce(pending, { politeness: "polite" });
  }

  try {
    const result = await action();
    const successMessage = typeof success === "function" ? success(result) : success;
    if (successMessage?.trim()) {
      announce(successMessage, { politeness: "polite" });
    }
    onSuccess?.(result);
    return result;
  } catch (err) {
    const extracted = extractErrorMessage(err, errorFallback);
    const errorMessage = typeof error === "function" ? error(err, extracted) : (error ?? extracted);
    if (announceError && errorMessage?.trim()) {
      announce(errorMessage, { politeness: "assertive" });
    }
    onError?.(err, errorMessage?.trim() || extracted);
    if (rethrow) {
      throw err;
    }
    return undefined;
  }
}

export interface ClipboardCopyController {
  copyText: (text: string, options: CopyTextOptions) => Promise<boolean>;
  clearCopied: () => void;
  activate: () => void;
  dispose: () => void;
}

/**
 * Creates a clipboard copy controller with temporary copied state, timer cleanup,
 * and polite/assertive live-region announcements.
 */
export function createClipboardCopyController(
  announce: AnnouncerContextValue["announce"],
  onCopiedKeyChange: (key: string | null) => void,
  writeText?: (text: string) => Promise<void>
): ClipboardCopyController {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let disposed = false;

  const clearTimer = () => {
    if (timer !== null) {
      clearTimeout(timer);
      timer = null;
    }
  };

  const clearCopied = () => {
    clearTimer();
    if (!disposed) {
      onCopiedKeyChange(null);
    }
  };

  const activate = () => {
    disposed = false;
  };

  const dispose = () => {
    disposed = true;
    clearTimer();
  };

  const copyText = async (text: string, options: CopyTextOptions): Promise<boolean> => {
    const {
      key = "default",
      successMessage,
      errorMessage = "Failed to copy to clipboard.",
      resetDelayMs = DEFAULT_COPY_RESET_MS,
      onError,
    } = options;

    try {
      const writer =
        writeText ??
        (typeof navigator !== "undefined" && typeof navigator.clipboard?.writeText === "function"
          ? (value: string) => navigator.clipboard.writeText(value)
          : null);

      if (!writer) {
        throw new Error("Clipboard access is unavailable.");
      }

      await writer(text);

      clearTimer();
      if (!disposed) {
        onCopiedKeyChange(key);
        if (resetDelayMs > 0) {
          timer = setTimeout(() => {
            timer = null;
            if (!disposed) {
              onCopiedKeyChange(null);
            }
          }, resetDelayMs);
        }
      }

      if (successMessage.trim()) {
        announce(successMessage, { politeness: "polite" });
      }
      return true;
    } catch (err) {
      const extracted = extractErrorMessage(err, "Failed to copy to clipboard.");
      const resolvedError =
        typeof errorMessage === "function" ? errorMessage(err, extracted) : errorMessage;
      if (resolvedError.trim()) {
        announce(resolvedError, { politeness: "assertive" });
      }
      onError?.(err, resolvedError);
      return false;
    }
  };

  return { copyText, clearCopied, activate, dispose };
}

/**
 * Pure filter-announcement tracker that skips the initial mount snapshot and
 * debounces subsequent polite count updates.
 */
export function createFilterAnnouncementTracker(
  initialKey: string,
  announce: AnnouncerContextValue["announce"],
  defaultDebounceMs = DEFAULT_FILTER_DEBOUNCE_MS
) {
  let lastKey = initialKey;

  return {
    update(
      nextKey: string,
      message: string | null | undefined,
      options: { enabled?: boolean; debounceMs?: number } = {}
    ): boolean {
      if (nextKey === lastKey) {
        return false;
      }
      lastKey = nextKey;

      const { enabled = true, debounceMs = defaultDebounceMs } = options;
      if (!enabled) {
        return false;
      }

      const trimmed = message?.trim();
      if (!trimmed) {
        return false;
      }

      announce(trimmed, { politeness: "polite", debounceMs });
      return true;
    },
  };
}

/**
 * Typed action-feedback hook over `useAnnouncer` for async mutations,
 * clipboard copy actions, and explicit polite/assertive status messages.
 */
export function useActionFeedback(): UseActionFeedbackResult {
  const { announce, clear } = useAnnouncer();
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const announceRef = useRef(announce);
  announceRef.current = announce;

  const clipboardControllerRef = useRef<ClipboardCopyController | null>(null);
  if (clipboardControllerRef.current === null) {
    clipboardControllerRef.current = createClipboardCopyController(
      (message, options) => announceRef.current(message, options),
      setCopiedKey
    );
  }

  useEffect(() => {
    const controller = clipboardControllerRef.current;
    controller?.activate();
    return () => {
      controller?.dispose();
    };
  }, []);

  const announcePolite = useCallback(
    (message: string, debounceMs?: number) => {
      announce(
        message,
        debounceMs ? { politeness: "polite", debounceMs } : { politeness: "polite" }
      );
    },
    [announce]
  );

  const announceAssertive = useCallback(
    (message: string) => {
      announce(message, { politeness: "assertive" });
    },
    [announce]
  );

  const runAction = useCallback(
    <T>(action: () => Promise<T>, options?: RunActionOptions<T>) =>
      executeFeedbackAction(announce, action, options),
    [announce]
  );

  const copyText = useCallback(
    (text: string, options: CopyTextOptions) =>
      clipboardControllerRef.current
        ? clipboardControllerRef.current.copyText(text, options)
        : Promise.resolve(false),
    []
  );

  const clearCopied = useCallback(() => {
    clipboardControllerRef.current?.clearCopied();
  }, []);

  const isCopied = useCallback((key = "default") => copiedKey === key, [copiedKey]);

  return useMemo<UseActionFeedbackResult>(
    () => ({
      announce,
      clear,
      announcePolite,
      announceAssertive,
      runAction,
      copyText,
      copiedKey,
      isCopied,
      clearCopied,
    }),
    [
      announce,
      clear,
      announcePolite,
      announceAssertive,
      runAction,
      copyText,
      copiedKey,
      isCopied,
      clearCopied,
    ]
  );
}

/**
 * Debounces polite filter result announcements by 350ms (configurable) using
 * `useAnnouncer` debounce support while skipping the initial mount.
 */
export function useFilterAnnouncement(
  message: string | null | undefined,
  options: UseFilterAnnouncementOptions = {}
): void {
  const { debounceMs = DEFAULT_FILTER_DEBOUNCE_MS, enabled = true, changeKey } = options;
  const { announce } = useAnnouncer();
  const effectiveKey = changeKey ?? message ?? "";

  const announceRef = useRef(announce);
  announceRef.current = announce;

  const trackerRef = useRef<ReturnType<typeof createFilterAnnouncementTracker> | null>(null);
  if (trackerRef.current === null) {
    trackerRef.current = createFilterAnnouncementTracker(
      effectiveKey,
      (msg, opts?: { politeness?: StatusPoliteness; debounceMs?: number }) =>
        announceRef.current(msg, opts),
      debounceMs
    );
  }

  useEffect(() => {
    trackerRef.current?.update(effectiveKey, message, { enabled, debounceMs });
  }, [effectiveKey, message, enabled, debounceMs]);
}
