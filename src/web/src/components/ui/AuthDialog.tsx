import axios from "axios";
import type React from "react";
import { useEffect, useId, useRef, useState } from "react";
import { exchangeSessionToken } from "../../utils/apiAuth";

export interface AuthDialogProps {
  isOpen: boolean;
  apiUrl: string;
}

export function AuthDialog({ isOpen, apiUrl }: AuthDialogProps) {
  const [token, setToken] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const titleId = useId();
  const descId = useId();
  const inputId = useId();

  useEffect(() => {
    if (isOpen) {
      setErrorMessage(null);
      inputRef.current?.focus();
    } else {
      setToken("");
      setErrorMessage(null);
      setSubmitting(false);
    }
  }, [isOpen]);

  if (!isOpen) {
    return null;
  }

  const handleSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = token.trim();
    if (!trimmed) {
      setErrorMessage("Enter the VibeTrace API token to sign in.");
      return;
    }

    setSubmitting(true);
    setErrorMessage(null);
    try {
      await exchangeSessionToken(apiUrl, trimmed);
      setToken("");
    } catch (err) {
      if (axios.isAxiosError(err) && err.response?.status === 401) {
        setErrorMessage("Invalid API token. Check VIBETRACE_API_TOKEN or your startup URL.");
      } else {
        setErrorMessage("Unable to sign in. Verify the VibeTrace server is reachable.");
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      style={{
        position: "fixed",
        inset: 0,
        zIndex: 2000,
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        backgroundColor: "rgba(9, 10, 15, 0.78)",
        backdropFilter: "blur(6px)",
        padding: "1rem",
      }}
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descId}
        style={{
          width: "100%",
          maxWidth: "420px",
          backgroundColor: "#11131c",
          border: "1px solid rgba(99, 102, 241, 0.35)",
          borderRadius: "12px",
          boxShadow: "0 20px 50px rgba(0, 0, 0, 0.6)",
          padding: "1.5rem",
          color: "#f8fafc",
          fontFamily: "inherit",
        }}
      >
        <h2
          id={titleId}
          style={{
            margin: "0 0 0.5rem 0",
            fontSize: "1.125rem",
            fontWeight: 600,
            color: "#f8fafc",
          }}
        >
          Sign in to VibeTrace Map Room
        </h2>
        <p
          id={descId}
          style={{
            margin: "0 0 1.125rem 0",
            fontSize: "0.875rem",
            lineHeight: 1.5,
            color: "#94a3b8",
          }}
        >
          Enter your <code style={{ color: "#c7d2fe" }}>VIBETRACE_API_TOKEN</code> to start an
          authenticated session, or open the one-time login URL printed by{" "}
          <code style={{ color: "#c7d2fe" }}>vibetrace serve</code>.
        </p>

        <form onSubmit={handleSubmit}>
          <label
            htmlFor={inputId}
            style={{
              display: "block",
              marginBottom: "0.4rem",
              fontSize: "0.8125rem",
              fontWeight: 500,
              color: "#cbd5e1",
            }}
          >
            API Token
          </label>
          <input
            ref={inputRef}
            id={inputId}
            type="password"
            name="api_token"
            autoComplete="off"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            placeholder="Paste VIBETRACE_API_TOKEN"
            disabled={submitting}
            style={{
              width: "100%",
              boxSizing: "border-box",
              padding: "0.625rem 0.75rem",
              borderRadius: "8px",
              border: "1px solid rgba(148, 163, 184, 0.3)",
              backgroundColor: "#0b0d14",
              color: "#f8fafc",
              fontSize: "0.875rem",
              outline: "none",
              marginBottom: "0.75rem",
            }}
          />

          {errorMessage && (
            <div
              role="alert"
              style={{
                marginBottom: "0.75rem",
                padding: "0.5rem 0.75rem",
                borderRadius: "6px",
                backgroundColor: "rgba(239, 68, 68, 0.14)",
                border: "1px solid rgba(239, 68, 68, 0.4)",
                color: "#fca5a5",
                fontSize: "0.8125rem",
              }}
            >
              {errorMessage}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            style={{
              width: "100%",
              padding: "0.65rem 1rem",
              borderRadius: "8px",
              border: "none",
              backgroundColor: submitting ? "#4338ca" : "#6366f1",
              color: "#ffffff",
              fontSize: "0.875rem",
              fontWeight: 600,
              cursor: submitting ? "wait" : "pointer",
            }}
          >
            {submitting ? "Signing in..." : "Sign in"}
          </button>
        </form>
      </div>
    </div>
  );
}
