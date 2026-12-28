import axios from "axios";
import { Check, RefreshCw } from "lucide-react";
import type React from "react";
import { useId, useRef, useState } from "react";
import { LabeledField } from "./LabeledField";

export interface ApprovalDispositionOption {
  value: string;
  label?: string;
}

export const SECURITY_DISPOSITION_OPTIONS: readonly ApprovalDispositionOption[] = [
  { value: "risk-accepted", label: "risk-accepted" },
  { value: "no-alternative", label: "no-alternative" },
  { value: "false-positive", label: "false-positive" },
  { value: "compensating-control", label: "compensating-control" },
];

export const QUALITY_DISPOSITION_OPTIONS: readonly ApprovalDispositionOption[] = [
  { value: "intentional", label: "intentional" },
  { value: "legacy", label: "legacy" },
  { value: "perf-critical", label: "perf-critical" },
];

export interface ApprovalComposerSubmit {
  rationale: string;
  tag?: string;
}

export interface ApprovalComposerProps {
  /** Optional disposition selector options. Omit when no disposition tag applies (e.g. splits). */
  dispositionOptions?: readonly ApprovalDispositionOption[];
  defaultDisposition?: string;
  dispositionLabel?: string;
  defaultRationale?: string;
  rationaleLabel?: string;
  rationalePlaceholder?: string;
  confirmLabel?: string;
  submittingLabel?: string;
  cancelLabel?: string;
  /** Optional contextual header rendered above the inputs (e.g. SHA-256 baseline hash). */
  header?: React.ReactNode;
  /** Compact density for narrow inspector cards. */
  compact?: boolean;
  onCancel: () => void;
  onConfirm: (payload: ApprovalComposerSubmit) => Promise<void>;
}

function formatApprovalError(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const detail =
      typeof err.response?.data === "object" &&
      err.response?.data !== null &&
      "detail" in err.response.data &&
      typeof (err.response.data as { detail?: unknown }).detail === "string"
        ? (err.response.data as { detail: string }).detail.trim()
        : null;
    if (detail) return detail;
    if (err.response) {
      return `Approval request failed (${err.response.status}).`;
    }
    if (err.request) {
      return "Could not reach the backend API. Please try again.";
    }
  }
  if (err instanceof Error && err.message.trim()) {
    return err.message.trim();
  }
  return "Approval request failed. Please try again.";
}

export function ApprovalComposer({
  dispositionOptions,
  defaultDisposition,
  dispositionLabel = "Disposition tag",
  defaultRationale = "",
  rationaleLabel = "Approval rationale",
  rationalePlaceholder = "Enter approval rationale...",
  confirmLabel = "Confirm Approval",
  submittingLabel = "Saving...",
  cancelLabel = "Cancel",
  header,
  compact = false,
  onCancel,
  onConfirm,
}: ApprovalComposerProps) {
  const hasDispositions = Boolean(dispositionOptions && dispositionOptions.length > 0);
  const initialTag = defaultDisposition ?? dispositionOptions?.[0]?.value ?? "";
  const [tag, setTag] = useState(initialTag);
  const [rationale, setRationale] = useState(defaultRationale);
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const errorId = useId();

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (submitting) return;

    const trimmed = rationale.trim();
    if (!trimmed) {
      setErrorMessage("Please enter an approval rationale before confirming.");
      inputRef.current?.focus();
      return;
    }

    setErrorMessage(null);
    setSubmitting(true);
    try {
      await onConfirm({
        rationale: trimmed,
        ...(hasDispositions ? { tag } : {}),
      });
    } catch (err) {
      setErrorMessage(formatApprovalError(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLFormElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      if (!submitting) {
        onCancel();
      }
    }
  };

  return (
    <form
      className={`vibe-approval-composer${compact ? " is-compact" : ""}`}
      onSubmit={handleSubmit}
      onKeyDown={handleKeyDown}
      noValidate
    >
      {header && <div className="vibe-approval-composer-header">{header}</div>}

      <div className="vibe-approval-composer-row">
        {hasDispositions && dispositionOptions && (
          <LabeledField label={dispositionLabel} visuallyHidden>
            {(fieldId) => (
              <select
                id={fieldId}
                className="vibe-select vibe-select-sm vibe-approval-composer-select"
                value={tag}
                disabled={submitting}
                onChange={(e) => setTag(e.target.value)}
              >
                {dispositionOptions.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label ?? opt.value}
                  </option>
                ))}
              </select>
            )}
          </LabeledField>
        )}

        <LabeledField label={rationaleLabel} visuallyHidden>
          {(fieldId) => (
            <input
              ref={inputRef}
              id={fieldId}
              type="text"
              className="vibe-input vibe-input-sm vibe-approval-composer-input"
              value={rationale}
              disabled={submitting}
              placeholder={rationalePlaceholder}
              aria-invalid={errorMessage ? "true" : undefined}
              aria-describedby={errorMessage ? errorId : undefined}
              onChange={(e) => {
                setRationale(e.target.value);
                if (errorMessage && e.target.value.trim()) {
                  setErrorMessage(null);
                }
              }}
            />
          )}
        </LabeledField>

        <div className="vibe-approval-composer-actions">
          <button
            type="button"
            className="vibe-btn vibe-btn-sm"
            disabled={submitting}
            onClick={onCancel}
          >
            {cancelLabel}
          </button>
          <button
            type="submit"
            className="vibe-btn vibe-btn-sm vibe-btn-success"
            disabled={submitting}
          >
            {submitting ? (
              <RefreshCw size={12} className="spin" aria-hidden="true" />
            ) : (
              <Check size={12} aria-hidden="true" />
            )}
            <span>{submitting ? submittingLabel : confirmLabel}</span>
          </button>
        </div>
      </div>

      {errorMessage && (
        <div id={errorId} role="alert" className="vibe-approval-composer-error">
          {errorMessage}
        </div>
      )}
    </form>
  );
}
