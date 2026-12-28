import axios from "axios";
import { Check, Copy, Sparkles } from "lucide-react";
import type React from "react";
import { useState } from "react";
import { useActionFeedback } from "../../../components/ui";

interface VibeBundleResponse {
  intent: string;
  target_symbol?: string;
  token_budget: number;
  estimated_tokens: number;
  formatted_prompt: string;
}

interface VibeBundleButtonProps {
  apiUrl: string;
  symbolName: string;
}

const VIBE_BUNDLE_BUDGET = 1500;

export const VibeBundleButton: React.FC<VibeBundleButtonProps> = ({ apiUrl, symbolName }) => {
  const [loading, setLoading] = useState(false);
  const [copiedTokens, setCopiedTokens] = useState<number | null>(null);
  const { runAction, copyText, isCopied, announceAssertive } = useActionFeedback();

  const handleCopyBundle = async () => {
    if (!symbolName || loading) return;
    setLoading(true);
    try {
      const data = await runAction(
        async () => {
          const res = await axios.get<VibeBundleResponse>(`${apiUrl}/api/vibe/bundle`, {
            params: {
              intent: symbolName,
              symbol: symbolName,
              budget: VIBE_BUNDLE_BUDGET,
            },
          });
          return res.data;
        },
        {
          pending: "Packing Vibe Bundle...",
          error: (_err, msg) => `Failed to pack Vibe Bundle: ${msg}`,
          onError: (err) => {
            console.error("Vibe bundle API error:", err);
          },
        }
      );

      if (!data) return;

      if (!data.formatted_prompt) {
        announceAssertive("Vibe Bundle returned an empty prompt.");
        return;
      }

      const tokens = data.estimated_tokens || 1000;
      const copied = await copyText(data.formatted_prompt, {
        successMessage: `Copied Vibe Bundle (${tokens} tokens)`,
        errorMessage: "Failed to copy Vibe Bundle to clipboard.",
        resetDelayMs: 2500,
        onError: (clipboardErr) => {
          console.warn("Failed to copy bundle prompt to clipboard:", clipboardErr);
        },
      });
      if (copied) {
        setCopiedTokens(tokens);
      }
    } finally {
      setLoading(false);
    }
  };

  const showCopied = isCopied() && copiedTokens !== null;

  return (
    <button
      type="button"
      onClick={handleCopyBundle}
      disabled={loading}
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        gap: 6,
        padding: "5px 10px",
        borderRadius: 6,
        background: showCopied ? "rgba(16, 185, 129, 0.2)" : "rgba(99, 102, 241, 0.15)",
        border: `1px solid ${showCopied ? "rgba(16, 185, 129, 0.4)" : "rgba(99, 102, 241, 0.35)"}`,
        color: showCopied ? "#34d399" : "#a5b4fc",
        fontSize: "11px",
        fontWeight: 600,
        cursor: loading ? "wait" : "pointer",
        transition: "all 0.15s ease",
      }}
    >
      {showCopied ? (
        <>
          <Check size={13} aria-hidden="true" />
          <span>Copied Bundle ({copiedTokens} tokens)</span>
        </>
      ) : loading ? (
        <>
          <Sparkles size={13} className="spin" aria-hidden="true" />
          <span>Packing Bundle...</span>
        </>
      ) : (
        <>
          <Copy size={13} aria-hidden="true" />
          <span>Copy Vibe Bundle</span>
        </>
      )}
    </button>
  );
};
