import axios from "axios";
import { Check, Copy, Sparkles } from "lucide-react";
import type React from "react";
import { useEffect, useRef, useState } from "react";
import { useAnnouncer } from "../../../components/ui";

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
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const { announce } = useAnnouncer();

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const handleCopyBundle = async () => {
    if (!symbolName || loading) return;
    setLoading(true);
    announce("Packing Vibe Bundle...", { politeness: "polite" });

    try {
      const res = await axios.get<VibeBundleResponse>(`${apiUrl}/api/vibe/bundle`, {
        params: {
          intent: symbolName,
          symbol: symbolName,
          budget: VIBE_BUNDLE_BUDGET,
        },
      });

      if (res.data?.formatted_prompt) {
        try {
          await navigator.clipboard.writeText(res.data.formatted_prompt);
          const tokens = res.data.estimated_tokens || 1000;
          setCopiedTokens(tokens);
          announce(`Copied Vibe Bundle (${tokens} tokens)`, { politeness: "polite" });
          if (copyTimerRef.current !== null) {
            clearTimeout(copyTimerRef.current);
          }
          copyTimerRef.current = setTimeout(() => {
            copyTimerRef.current = null;
            setCopiedTokens(null);
          }, 2500);
        } catch (clipboardErr) {
          console.warn("Failed to copy bundle prompt to clipboard:", clipboardErr);
        }
      }
    } catch (err) {
      console.error("Vibe bundle API error:", err);
    } finally {
      setLoading(false);
    }
  };

  return (
    <button
      type="button"
      className={`vibe-btn vibe-btn-sm${copiedTokens !== null ? " vibe-btn-agent-active" : ""}`}
      onClick={handleCopyBundle}
      disabled={loading}
    >
      {copiedTokens !== null ? (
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
