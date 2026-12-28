import type React from "react";
import { useCallback, useEffect, useId, useRef, useState } from "react";

export interface DisclosureTriggerProps {
  ref: React.RefObject<HTMLButtonElement | null>;
  type: "button";
  "aria-expanded": boolean;
  "aria-controls"?: string;
  "aria-haspopup"?: React.AriaAttributes["aria-haspopup"];
  onClick: () => void;
}

export interface DisclosurePanelProps {
  id: string;
}

export interface DisclosureRenderProps {
  open: boolean;
  setOpen: (next: boolean) => void;
  toggle: () => void;
  panelId: string;
  triggerRef: React.RefObject<HTMLButtonElement | null>;
  triggerProps: DisclosureTriggerProps;
  panelProps: DisclosurePanelProps;
  containerProps: {
    ref: React.RefObject<HTMLDivElement | null>;
    onKeyDown: (e: React.KeyboardEvent) => void;
  };
}

export interface DisclosureProps {
  /** Controlled open state. */
  open?: boolean;
  /** Initial open state for uncontrolled usage. */
  defaultOpen?: boolean;
  /** Callback when open state changes. */
  onOpenChange?: (open: boolean) => void;
  /** Dismiss on Escape key when focus is within the disclosure (default true). */
  closeOnEscape?: boolean;
  /** Optional aria-haspopup attribute on the trigger button. */
  haspopup?: React.AriaAttributes["aria-haspopup"];
  children: (props: DisclosureRenderProps) => React.ReactNode;
}

export function Disclosure({
  open: controlledOpen,
  defaultOpen = false,
  onOpenChange,
  closeOnEscape = true,
  haspopup,
  children,
}: DisclosureProps) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const isControlled = controlledOpen !== undefined;
  const open = isControlled ? controlledOpen : uncontrolledOpen;

  const panelId = useId();
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  const setOpen = useCallback(
    (next: boolean) => {
      if (!isControlled) {
        setUncontrolledOpen(next);
      }
      onOpenChange?.(next);
    },
    [isControlled, onOpenChange]
  );

  const toggle = useCallback(() => {
    setOpen(!open);
  }, [open, setOpen]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (closeOnEscape && open && e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
        queueMicrotask(() => {
          triggerRef.current?.focus();
        });
      }
    },
    [closeOnEscape, open, setOpen]
  );

  useEffect(() => {
    if (!closeOnEscape || !open) return;
    const handleDocumentKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const container = containerRef.current;
      if (container && document.activeElement && container.contains(document.activeElement)) {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
        queueMicrotask(() => {
          triggerRef.current?.focus();
        });
      }
    };
    document.addEventListener("keydown", handleDocumentKeyDown, true);
    return () => document.removeEventListener("keydown", handleDocumentKeyDown, true);
  }, [closeOnEscape, open, setOpen]);

  const triggerProps: DisclosureTriggerProps = {
    ref: triggerRef,
    type: "button",
    "aria-expanded": open,
    ...(open ? { "aria-controls": panelId } : {}),
    ...(haspopup ? { "aria-haspopup": haspopup } : {}),
    onClick: toggle,
  };

  return (
    <>
      {children({
        open,
        setOpen,
        toggle,
        panelId,
        triggerRef,
        triggerProps,
        panelProps: { id: panelId },
        containerProps: {
          ref: containerRef,
          onKeyDown: handleKeyDown,
        },
      })}
    </>
  );
}
