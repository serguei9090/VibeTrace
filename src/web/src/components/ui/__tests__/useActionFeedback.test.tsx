import { describe, expect, test } from "bun:test";
import { AxiosError, AxiosHeaders } from "axios";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  type AnnounceOptions,
  createClipboardCopyController,
  createFilterAnnouncementTracker,
  DEFAULT_FILTER_DEBOUNCE_MS,
  executeFeedbackAction,
  extractErrorMessage,
  LiveAnnouncerProvider,
  useActionFeedback,
  useFilterAnnouncement,
} from "../index";

interface RecordedAnnouncement {
  message: string;
  options?: AnnounceOptions;
}

function createMockAnnouncer() {
  const calls: RecordedAnnouncement[] = [];
  const announce = (message: string, options?: AnnounceOptions) => {
    calls.push({ message, options });
  };
  return { calls, announce };
}

function makeAxiosError(message: string, data?: unknown): AxiosError {
  const headers = new AxiosHeaders();
  return new AxiosError(
    message,
    "ERR_BAD_RESPONSE",
    { headers },
    {},
    data !== undefined
      ? {
          data,
          status: 500,
          statusText: "Internal Server Error",
          headers,
          config: { headers },
        }
      : undefined
  );
}

describe("extractErrorMessage", () => {
  test("extracts detail from Axios error response data", () => {
    const err = makeAxiosError("Request failed with status code 500", {
      detail: "Index database is locked",
    });
    expect(extractErrorMessage(err)).toBe("Index database is locked");
  });

  test("extracts message from Axios error response data when detail is absent", () => {
    const err = makeAxiosError("Request failed", { message: "Catalog not found" });
    expect(extractErrorMessage(err)).toBe("Catalog not found");
  });

  test("extracts string body from Axios error response", () => {
    const err = makeAxiosError("Request failed", "Upstream timeout");
    expect(extractErrorMessage(err)).toBe("Upstream timeout");
  });

  test("falls back to Axios error.message when response data has no detail", () => {
    const err = makeAxiosError("Network Error");
    expect(extractErrorMessage(err)).toBe("Network Error");
  });

  test("extracts standard Error message, raw string, or fallback", () => {
    expect(extractErrorMessage(new Error("Permission denied"))).toBe("Permission denied");
    expect(extractErrorMessage("Custom failure")).toBe("Custom failure");
    expect(extractErrorMessage(null, "Default fallback")).toBe("Default fallback");
  });
});

describe("executeFeedbackAction (runAction)", () => {
  test("announces polite pending and polite success builder on resolution", async () => {
    const { calls, announce } = createMockAnnouncer();
    const result = await executeFeedbackAction(announce, async () => ({ count: 3 }), {
      pending: "Syncing catalogs...",
      success: (res) => `Synced ${res.count} catalogs.`,
    });

    expect(result).toEqual({ count: 3 });
    expect(calls).toEqual([
      { message: "Syncing catalogs...", options: { politeness: "polite" } },
      { message: "Synced 3 catalogs.", options: { politeness: "polite" } },
    ]);
  });

  test("announces assertive extracted Axios error message on rejection", async () => {
    const { calls, announce } = createMockAnnouncer();
    let capturedError = "";

    const result = await executeFeedbackAction(
      announce,
      async () => {
        throw makeAxiosError("Request failed", { detail: "Approval backend error" });
      },
      {
        pending: "Approving finding...",
        error: (_err, msg) => `Approval failed: ${msg}`,
        onError: (_err, msg) => {
          capturedError = msg;
        },
      }
    );

    expect(result).toBeUndefined();
    expect(capturedError).toBe("Approval failed: Approval backend error");
    expect(calls).toEqual([
      { message: "Approving finding...", options: { politeness: "polite" } },
      { message: "Approval failed: Approval backend error", options: { politeness: "assertive" } },
    ]);
  });

  test("suppresses assertive announcement when announceError is false to avoid double announcements", async () => {
    const { calls, announce } = createMockAnnouncer();
    let inlineError = "";

    await executeFeedbackAction(
      announce,
      async () => {
        throw new Error("Delete failed");
      },
      {
        announceError: false,
        onError: (_err, msg) => {
          inlineError = msg;
        },
      }
    );

    expect(inlineError).toBe("Delete failed");
    expect(calls).toEqual([]);
  });
});

describe("createClipboardCopyController (copyText)", () => {
  test("announces polite success and resets copied key after resetDelayMs", async () => {
    const { calls, announce } = createMockAnnouncer();
    const keyHistory: Array<string | null> = [];
    const written: string[] = [];

    const controller = createClipboardCopyController(
      announce,
      (key) => keyHistory.push(key),
      async (text) => {
        written.push(text);
      }
    );

    const ok = await controller.copyText("fix prompt text", {
      key: "finding-1",
      successMessage: "Copied fix prompt for CWE-78.",
      resetDelayMs: 25,
    });

    expect(ok).toBe(true);
    expect(written).toEqual(["fix prompt text"]);
    expect(keyHistory).toEqual(["finding-1"]);
    expect(calls).toEqual([
      { message: "Copied fix prompt for CWE-78.", options: { politeness: "polite" } },
    ]);

    await new Promise((resolve) => setTimeout(resolve, 45));
    expect(keyHistory).toEqual(["finding-1", null]);
    controller.dispose();
  });

  test("announces assertive error when clipboard write rejects", async () => {
    const { calls, announce } = createMockAnnouncer();
    const keyHistory: Array<string | null> = [];
    let reportedError = "";

    const controller = createClipboardCopyController(
      announce,
      (key) => keyHistory.push(key),
      async () => {
        throw new Error("NotAllowedError: clipboard permission denied");
      }
    );

    const ok = await controller.copyText("secret prompt", {
      successMessage: "Copied prompt.",
      errorMessage: (_err, msg) => `Clipboard error: ${msg}`,
      onError: (_err, msg) => {
        reportedError = msg;
      },
    });

    expect(ok).toBe(false);
    expect(keyHistory).toEqual([]);
    expect(reportedError).toBe("Clipboard error: NotAllowedError: clipboard permission denied");
    expect(calls).toEqual([
      {
        message: "Clipboard error: NotAllowedError: clipboard permission denied",
        options: { politeness: "assertive" },
      },
    ]);
    controller.dispose();
  });

  test("cleans up pending reset timer on dispose so unmounted components never update state", async () => {
    const { announce } = createMockAnnouncer();
    const keyHistory: Array<string | null> = [];

    const controller = createClipboardCopyController(
      announce,
      (key) => keyHistory.push(key),
      async () => {}
    );

    await controller.copyText("hello", {
      key: "item-a",
      successMessage: "Copied.",
      resetDelayMs: 25,
    });
    expect(keyHistory).toEqual(["item-a"]);

    // Simulate unmount before timer fires
    controller.dispose();
    await new Promise((resolve) => setTimeout(resolve, 45));
    expect(keyHistory).toEqual(["item-a"]);

    // Verify activate() re-enables state updates (React 19 StrictMode remount)
    controller.activate();
    await controller.copyText("hello again", {
      key: "item-b",
      successMessage: "Copied again.",
      resetDelayMs: 20,
    });
    expect(keyHistory).toEqual(["item-a", "item-b"]);
    controller.dispose();
  });
});

describe("createFilterAnnouncementTracker (useFilterAnnouncement)", () => {
  test("skips initial mount and debounces subsequent filter updates by 350ms", () => {
    const { calls, announce } = createMockAnnouncer();
    const tracker = createFilterAnnouncementTracker("|all|all|all", announce);

    // Initial mount snapshot is skipped
    expect(tracker.update("|all|all|all", "Showing 5 untested symbols.")).toBe(false);
    expect(calls).toEqual([]);

    // User types a filter query -> polite debounced announcement (350ms)
    expect(tracker.update("app|all|all|all", "Showing 1 untested symbol.")).toBe(true);
    expect(calls).toEqual([
      {
        message: "Showing 1 untested symbol.",
        options: { politeness: "polite", debounceMs: DEFAULT_FILTER_DEBOUNCE_MS },
      },
    ]);

    // Same filter key on re-render -> skipped
    expect(tracker.update("app|all|all|all", "Showing 1 untested symbol.")).toBe(false);
    expect(calls).toHaveLength(1);

    // Disabled tab (e.g., checklist) -> skipped
    expect(tracker.update("app|actionable|all|all", "Showing 0 splits.", { enabled: false })).toBe(
      false
    );
    expect(calls).toHaveLength(1);
  });
});

describe("useActionFeedback & useFilterAnnouncement barrel exports", () => {
  test("render cleanly inside LiveAnnouncerProvider", () => {
    function SampleConsumer() {
      const feedback = useActionFeedback();
      useFilterAnnouncement("Showing 2 results.", { changeKey: "initial" });
      return React.createElement(
        "button",
        { type: "button", "data-copied": String(feedback.isCopied()) },
        "Copy"
      );
    }

    const html = renderToStaticMarkup(
      React.createElement(LiveAnnouncerProvider, null, React.createElement(SampleConsumer))
    );
    expect(html).toContain('data-copied="false"');
    expect(html).toContain('data-announcer="polite"');
    expect(html).toContain('data-announcer="assertive"');
  });
});
