import type React from "react";
import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";

const FOCUSABLE_SELECTOR = [
  "a[href]",
  "button:not([disabled])",
  "input:not([disabled])",
  "select:not([disabled])",
  "textarea:not([disabled])",
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (el) => !el.hasAttribute("disabled") && el.getAttribute("aria-hidden") !== "true"
  );
}

function focusRelativeToTrigger(trigger: HTMLElement, direction: 1 | -1) {
  const allFocusable = getFocusableElements(document.body);
  const triggerIndex = allFocusable.indexOf(trigger);
  if (triggerIndex === -1) {
    trigger.focus();
    return;
  }
  const target = allFocusable[triggerIndex + direction];
  if (target) {
    target.focus();
  } else {
    trigger.focus();
  }
}

export interface DisclosureTriggerProps {
  ref: React.RefObject<HTMLButtonElement | null>;
  type: "button";
  "aria-expanded": boolean;
  "aria-controls": string;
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
  panelRef: React.RefObject<HTMLDivElement | null>;
  triggerProps: DisclosureTriggerProps;
  panelProps: DisclosurePanelProps;
  containerProps: {
    ref: React.RefObject<HTMLDivElement | null>;
    onKeyDown: (e: React.KeyboardEvent) => void;
  };
  /**
   * Renders the disclosure panel inline (default) or portaled into document.body
   * anchored to triggerRef when `portal` is enabled.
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
  /** Render the panel inside a fixed-position portal anchored to triggerRef (default false). */
  portal?: boolean;
  /** Vertical gap in pixels between triggerRef and the portaled panel (default 6). */
  portalOffset?: number;
  /** Minimum viewport margin in pixels when clamping a portaled panel (default 12). */
  portalViewportPadding?: number;
  /** Dismiss when clicking outside the trigger and panel (defaults to `portal`). */
  closeOnOutsideClick?: boolean;
  children: (props: DisclosureRenderProps) => React.ReactNode;
}

interface PortalPosition {
  top: number;
  left: number;
  maxWidth: number;
  maxHeight: number;
}

export function Disclosure({
  open: controlledOpen,
  defaultOpen = false,
  onOpenChange,
  closeOnEscape = true,
  haspopup,
  portal = false,
  portalOffset = 6,
  portalViewportPadding = 12,
  closeOnOutsideClick,
  children,
}: DisclosureProps) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const isControlled = controlledOpen !== undefined;
  const open = isControlled ? controlledOpen : uncontrolledOpen;
  const shouldCloseOnOutsideClick = closeOnOutsideClick ?? portal;

  const panelId = useId();
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const [portalPosition, setPortalPosition] = useState<PortalPosition | null>(null);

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

  const dismissAndRestoreFocus = useCallback(() => {
    setOpen(false);
    queueMicrotask(() => {
      triggerRef.current?.focus();
    });
  }, [setOpen]);

  const updatePortalPosition = useCallback(() => {
    if (!portal || !open) return;
    const trigger = triggerRef.current;
    if (!trigger) return;

    const triggerRect = trigger.getBoundingClientRect();
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    const padding = portalViewportPadding;

    const panelEl = panelRef.current;
    const measuredWidth = panelEl?.offsetWidth || 280;
    const measuredHeight = panelEl?.offsetHeight || 0;

    const maxWidth = Math.max(160, viewportWidth - padding * 2);
    const effectiveWidth = Math.min(measuredWidth, maxWidth);

    const unclampedLeft = triggerRect.left;
    const maxLeft = Math.max(padding, viewportWidth - effectiveWidth - padding);
    const left = Math.min(Math.max(padding, unclampedLeft), maxLeft);

    const belowTop = triggerRect.bottom + portalOffset;
    const spaceBelow = viewportHeight - belowTop - padding;
    const spaceAbove = triggerRect.top - portalOffset - padding;

    let top = belowTop;
    let maxHeight = Math.max(120, spaceBelow);

    if (measuredHeight > 0 && belowTop + measuredHeight > viewportHeight - padding) {
      if (spaceAbove > spaceBelow && spaceAbove >= measuredHeight) {
        top = Math.max(padding, triggerRect.top - portalOffset - measuredHeight);
        maxHeight = Math.max(120, spaceAbove);
      } else {
        top = Math.max(padding, Math.min(belowTop, viewportHeight - padding - 120));
        maxHeight = Math.max(120, viewportHeight - top - padding);
      }
    }

    setPortalPosition({ top, left, maxWidth, maxHeight });
  }, [portal, open, portalOffset, portalViewportPadding]);

  useLayoutEffect(() => {
    if (!portal || !open) {
      setPortalPosition(null);
      return;
    }
    updatePortalPosition();
  }, [portal, open, updatePortalPosition]);

  useEffect(() => {
    if (!portal || !open) return;

    const handleReposition = () => updatePortalPosition();
    window.addEventListener("resize", handleReposition);
    window.addEventListener("scroll", handleReposition, true);
    const vv = window.visualViewport;
    vv?.addEventListener("resize", handleReposition);
    vv?.addEventListener("scroll", handleReposition);

    let resizeObserver: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined" && panelRef.current) {
      resizeObserver = new ResizeObserver(handleReposition);
      resizeObserver.observe(panelRef.current);
    }

    return () => {
      window.removeEventListener("resize", handleReposition);
      window.removeEventListener("scroll", handleReposition, true);
      vv?.removeEventListener("resize", handleReposition);
      vv?.removeEventListener("scroll", handleReposition);
      resizeObserver?.disconnect();
    };
  }, [portal, open, updatePortalPosition]);

  const handleContainerKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (closeOnEscape && open && e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        dismissAndRestoreFocus();
        return;
      }

      if (portal && open && e.key === "Tab" && !e.shiftKey && e.target === triggerRef.current) {
        const panelEl = panelRef.current;
        if (!panelEl) return;
        const focusables = getFocusableElements(panelEl);
        if (focusables.length > 0) {
          e.preventDefault();
          focusables[0].focus();
        } else {
          // Close non-interactive portaled panel on Tab-out so focus continues cleanly
          setOpen(false);
        }
      }
    },
    [closeOnEscape, open, portal, dismissAndRestoreFocus, setOpen]
  );

  const handlePortalKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (closeOnEscape && open && e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        dismissAndRestoreFocus();
        return;
      }

      if (portal && open && e.key === "Tab") {
        const panelEl = panelRef.current;
        const trigger = triggerRef.current;
        if (!panelEl || !trigger) return;

        const focusables = getFocusableElements(panelEl);
        const active = document.activeElement as HTMLElement | null;

        if (e.shiftKey) {
          if (focusables.length === 0 || active === panelEl || active === focusables[0]) {
            e.preventDefault();
            trigger.focus();
          }
        } else if (
          focusables.length === 0 ||
          active === panelEl ||
          active === focusables[focusables.length - 1]
        ) {
          e.preventDefault();
          setOpen(false);
          queueMicrotask(() => {
            focusRelativeToTrigger(trigger, 1);
          });
        }
      }
    },
    [closeOnEscape, open, portal, dismissAndRestoreFocus, setOpen]
  );

  useEffect(() => {
    if (!closeOnEscape || !open) return;
    const handleDocumentKeyDown = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const active = document.activeElement;
      if (!active) return;
      const inContainer = Boolean(containerRef.current?.contains(active));
      const inPortalPanel = Boolean(panelRef.current?.contains(active));
      if (inContainer || inPortalPanel) {
        e.preventDefault();
        e.stopPropagation();
        dismissAndRestoreFocus();
      }
    };
    document.addEventListener("keydown", handleDocumentKeyDown, true);
    return () => document.removeEventListener("keydown", handleDocumentKeyDown, true);
  }, [closeOnEscape, open, dismissAndRestoreFocus]);

  useEffect(() => {
    if (!shouldCloseOnOutsideClick || !open) return;
    const handlePointerDown = (e: MouseEvent) => {
      const target = e.target as Node | null;
      if (!target) return;
      if (containerRef.current?.contains(target) || panelRef.current?.contains(target)) {
        return;
      }
      setOpen(false);
    };
    document.addEventListener("mousedown", handlePointerDown, true);
    return () => document.removeEventListener("mousedown", handlePointerDown, true);
  }, [shouldCloseOnOutsideClick, open, setOpen]);

  const triggerProps: DisclosureTriggerProps = {
    ref: triggerRef,
    type: "button",
    "aria-expanded": open,
    "aria-controls": panelId,
    ...(haspopup ? { "aria-haspopup": haspopup } : {}),
    onClick: toggle,
  };

  const renderPanel = useCallback(
    (content: React.ReactNode) => {
      if (!open || !content) return null;
      if (!portal || typeof document === "undefined") {
        return content;
      }

      const top =
        portalPosition?.top ??
        (triggerRef.current?.getBoundingClientRect().bottom ?? 0) + portalOffset;
      const left =
        portalPosition?.left ??
        triggerRef.current?.getBoundingClientRect().left ??
        portalViewportPadding;

      return createPortal(
        // biome-ignore lint/a11y/noStaticElementInteractions: portal wrapper delegates Escape/Tab keyboard navigation for portaled disclosure content
        <div
          ref={panelRef}
          onKeyDown={handlePortalKeyDown}
          style={{
            position: "fixed",
            top,
            left,
            maxWidth: portalPosition?.maxWidth ?? `calc(100vw - ${portalViewportPadding * 2}px)`,
            maxHeight: portalPosition?.maxHeight,
            zIndex: "var(--z-dropdown)",
          }}
        >
          {content}
        </div>,
        document.body
      );
    },
    [open, portal, portalPosition, portalOffset, portalViewportPadding, handlePortalKeyDown]
  );

  return (
    <>
      {children({
        open,
        setOpen,
        toggle,
        panelId,
        triggerRef,
        panelRef,
        triggerProps,
        panelProps: { id: panelId },
        containerProps: {
          ref: containerRef,
          onKeyDown: handleContainerKeyDown,
        },
        renderPanel,
      })}
    </>
  );
}
