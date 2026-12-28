import { describe, expect, test } from "bun:test";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  ApprovalComposer,
  QUALITY_DISPOSITION_OPTIONS,
  SECURITY_DISPOSITION_OPTIONS,
} from "../index";

describe("ApprovalComposer", () => {
  test("renders shared .vibe-select, .vibe-input, and .vibe-btn classes with accessible labels", () => {
    const html = renderToStaticMarkup(
      React.createElement(ApprovalComposer, {
        dispositionOptions: SECURITY_DISPOSITION_OPTIONS,
        defaultDisposition: "risk-accepted",
        onCancel: () => {},
        onConfirm: async () => {},
      })
    );

    expect(html).toContain("vibe-approval-composer");
    expect(html).toContain("vibe-select vibe-select-sm");
    expect(html).toContain("vibe-input vibe-input-sm");
    expect(html).toContain("vibe-btn vibe-btn-sm");
    expect(html).toContain("vibe-btn vibe-btn-sm vibe-btn-success");
    expect(html).toContain("Disposition tag");
    expect(html).toContain("Approval rationale");
    expect(html).toContain("Cancel");
    expect(html).toContain("Confirm Approval");

    for (const opt of SECURITY_DISPOSITION_OPTIONS) {
      expect(html).toContain(`value="${opt.value}"`);
    }
  });

  test("omits disposition select when dispositionOptions is not provided and renders optional header", () => {
    const html = renderToStaticMarkup(
      React.createElement(ApprovalComposer, {
        compact: true,
        header: React.createElement("span", null, "Approve SHA-256 baseline (deadbeef):"),
        rationaleLabel: "Review rationale",
        confirmLabel: "Confirm Baseline",
        onCancel: () => {},
        onConfirm: async () => {},
      })
    );

    expect(html).toContain("vibe-approval-composer is-compact");
    expect(html).not.toContain("<select");
    expect(html).toContain("Approve SHA-256 baseline (deadbeef):");
    expect(html).toContain("Review rationale");
    expect(html).toContain("Confirm Baseline");
  });

  test("exposes full security and quality disposition option lists", () => {
    expect(SECURITY_DISPOSITION_OPTIONS.map((o) => o.value)).toEqual([
      "risk-accepted",
      "no-alternative",
      "false-positive",
      "compensating-control",
    ]);
    expect(QUALITY_DISPOSITION_OPTIONS.map((o) => o.value)).toEqual([
      "intentional",
      "legacy",
      "perf-critical",
    ]);
  });
});
