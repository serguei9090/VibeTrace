import type React from "react";
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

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
  /**
   * Renders the disclosure panel content. When `portal` is enabled on `Disclosure`,
   * mounts the panel into `document.body` positioned beneath the trigger at `var(--z-dropdown)`.
   */
  renderPanel: (content: React.ReactNode) => React.ReactNode;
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
  /** Mount the panel in `document.body` via React portal to avoid clipping in overflow containers. */
  portal?: boolean;
  /** Vertical gap in pixels between trigger bottom and portaled panel top (default 6). */
  portalOffset?: number;
  children: (props: DisclosureRenderProps) => React.ReactNode;
}

interface PortalPosition {
  top: number;
  left: number;
}

interface EscapeStackEntry {
  containsActiveElement: (active: Element | null) => boolean;
  dismiss: () => void;
}

const openEscapeDisclosures: EscapeStackEntry[] = [];
let documentEscapeListenerAttached = false;

function handleSharedDocumentEscape(e: KeyboardEvent) {
  if (e.key !== "Escape" || e.defaultPrevented) return;
  const active = document.activeElement;
  for (let i = openEscapeDisclosures.length - 1; i >= 0; i -= 1) {
    const entry = openEscapeDisclosures[i];
    if (entry.containsActiveElement(active)) {
      e.preventDefault();
      e.stopPropagation();
      entry.dismiss();
      return;
    }
  }
}

function registerEscapeDisclosure(entry: EscapeStackEntry): () => void {
  openEscapeDisclosures.push(entry);
  if (!documentEscapeListenerAttached && typeof document !== "undefined") {
    document.addEventListener("keydown", handleSharedDocumentEscape, true);
    documentEscapeListenerAttached = true;
  }
  return () => {
    const idx = openEscapeDisclosures.indexOf(entry);
    if (idx !== -1) {
      openEscapeDisclosures.splice(idx, 1);
    }
    if (
      openEscapeDisclosures.length === 0 &&
      documentEscapeListenerAttached &&
      typeof document !== "undefined"
    ) {
      document.removeEventListener("keydown", handleSharedDocumentEscape, true);
      documentEscapeListenerAttached = false;
    }
  };
}

export function Disclosure({
  open: controlledOpen,
  defaultOpen = false,
  onOpenChange,
  closeOnEscape = true,
  haspopup,
  portal = false,
  portalOffset = 6,
  children,
}: DisclosureProps) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const isControlled = controlledOpen !== undefined;
  const open = isControlled ? controlledOpen : uncontrolledOpen;

  const panelId = useId();
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const portalRef = useRef<HTMLDivElement | null>(null);
  const [portalPos, setPortalPos] = useState<PortalPosition>({ top: 0, left: 8 });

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

  const updatePortalPosition = useCallback(() => {
    if (!portal || !open || typeof window === "undefined") return;
    const triggerEl = triggerRef.current;
    if (!triggerEl) return;

    const triggerRect = triggerEl.getBoundingClientRect();
    const panelWidth = portalRef.current?.offsetWidth ?? 280;
    const margin = 8;
    const maxLeft = Math.max(margin, window.innerWidth - panelWidth - margin);
    const clampedLeft = Math.min(Math.max(margin, triggerRect.left), maxLeft);
    const top = Math.max(margin, triggerRect.bottom + portalOffset);

    setPortalPos((prev) =>
      prev.top === top && prev.left === clampedLeft ? prev : { top, left: clampedLeft }
    );
  }, [portal, open, portalOffset]);

  useLayoutEffect(() => {
    if (!portal || !open) return;
    updatePortalPosition();
  }, [portal, open, updatePortalPosition]);

  useEffect(() => {
    if (!portal || !open || typeof window === "undefined") return;
    updatePortalPosition();

    const handleReposition = () => updatePortalPosition();
    window.addEventListener("resize", handleReposition);
    // Capture phase ensures horizontal scrolls inside ancestors like `.vibe-header` reposition the portal.
    window.addEventListener("scroll", handleReposition, true);

    return () => {
      window.removeEventListener("resize", handleReposition);
      window.removeEventListener("scroll", handleReposition, true);
    };
  }, [portal, open, updatePortalPosition]);

  useEffect(() => {
    if (!portal || !open || typeof document === "undefined") return;
    const handlePointerDown = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (containerRef.current?.contains(target) || portalRef.current?.contains(target)) {
        return;
      }
      setOpen(false);
    };
    document.addEventListener("mousedown", handlePointerDown, true);
    return () => document.removeEventListener("mousedown", handlePointerDown, true);
  }, [portal, open, setOpen]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (closeOnEscape && open && e.key === "Escape" && !e.defaultPrevented) {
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
    return registerEscapeDisclosure({
      containsActiveElement: (active) => {
        const inContainer = Boolean(active && containerRef.current?.contains(active));
        const inPortal = Boolean(active && portalRef.current?.contains(active));
        return inContainer || inPortal;
      },
      dismiss: () => {
        setOpen(false);
        queueMicrotask(() => {
          triggerRef.current?.focus();
        });
      },
    });
  }, [closeOnEscape, open, setOpen]);

  const triggerProps: DisclosureTriggerProps = {
    ref: triggerRef,
    type: "button",
    "aria-expanded": open,
    ...(open ? { "aria-controls": panelId } : {}),
    ...(haspopup ? { "aria-haspopup": haspopup } : {}),
    onClick: toggle,
  };

  const renderPanel = useCallback(
    (content: React.ReactNode): React.ReactNode => {
      if (!open) return null;
      if (!portal || typeof document === "undefined") {
        return content;
      }
      return createPortal(
        <div
          ref={portalRef}
          className="vibe-disclosure-portal"
          style={{
            position: "fixed",
            top: portalPos.top,
            left: portalPos.left,
            zIndex: "var(--z-dropdown)",
          }}
        >
          {content}
        </div>,
        document.body
      );
    },
    [open, portal, portalPos.top, portalPos.left]
  );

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
        renderPanel,
      })}
    </>
  );
}
