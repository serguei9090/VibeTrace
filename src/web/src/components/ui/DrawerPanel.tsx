import { X } from "lucide-react";
import type React from "react";
import { useEffect, useId, useRef } from "react";
import { IconButton } from "./IconButton";
import { useDrawerFocus } from "./useDrawerFocus";

export type DrawerPanelVariant = "dialog" | "complementary";

interface RegisteredDrawer {
  id: string;
  slot?: string;
  getElement: () => HTMLElement | null;
  onClose: () => void;
}

const openDrawerStack: RegisteredDrawer[] = [];

interface SlotOccupant {
  id: string;
  onClose: () => void;
}

const activeSlotOccupants = new Map<string, SlotOccupant>();

/**
 * Claims an exclusive overlay slot (e.g. "right-rail"), closing any previous occupant
 * registered in the same slot so overlays never stack over each other.
 */
export function claimOverlaySlot(slot: string, id: string, onClose: () => void) {
  const existing = activeSlotOccupants.get(slot);
  if (existing && existing.id !== id) {
    activeSlotOccupants.delete(slot);
    existing.onClose();
  }
  activeSlotOccupants.set(slot, { id, onClose });
}

/** Releases an exclusive overlay slot if still held by the given occupant id. */
export function releaseOverlaySlot(slot: string, id: string) {
  const existing = activeSlotOccupants.get(slot);
  if (existing?.id === id) {
    activeSlotOccupants.delete(slot);
  }
}

function handleGlobalDrawerEscape(e: KeyboardEvent) {
  if (e.key !== "Escape" || e.defaultPrevented || openDrawerStack.length === 0) {
    return;
  }

  const active = document.activeElement;
  let target: RegisteredDrawer | undefined;

  if (active) {
    for (let i = openDrawerStack.length - 1; i >= 0; i--) {
      const el = openDrawerStack[i].getElement();
      if (el?.contains(active)) {
        target = openDrawerStack[i];
        break;
      }
    }
  }

  if (!target) {
    target = openDrawerStack[openDrawerStack.length - 1];
  }

  if (target) {
    e.preventDefault();
    e.stopPropagation();
    target.onClose();
  }
}

function registerOpenDrawer(entry: RegisteredDrawer) {
  const existingIdx = openDrawerStack.findIndex((d) => d.id === entry.id);
  if (existingIdx !== -1) {
    openDrawerStack.splice(existingIdx, 1);
  }
  const wasEmpty = openDrawerStack.length === 0;
  openDrawerStack.push(entry);
  if (wasEmpty) {
    // Bubble phase ensures inner Disclosure capture-phase Escape listeners run first.
    document.addEventListener("keydown", handleGlobalDrawerEscape, false);
  }
}

function unregisterOpenDrawer(id: string) {
  const idx = openDrawerStack.findIndex((d) => d.id === id);
  if (idx !== -1) {
    openDrawerStack.splice(idx, 1);
  }
  if (openDrawerStack.length === 0) {
    document.removeEventListener("keydown", handleGlobalDrawerEscape, false);
  }
}

export interface DrawerPanelProps {
  /** Whether the drawer is open. */
  open: boolean;
  /** Callback invoked when the drawer requests dismissal via close button or Escape. */
  onClose: () => void;
  /** Accessible title rendered inside an <h2> heading linked via aria-labelledby. */
  title: React.ReactNode;
  /**
   * Container semantics:
   * - "complementary" renders a named <aside> landmark (WCAG H101, ARIA13).
   * - "dialog" renders a non-modal role="dialog" aria-modal="false" container (WCAG G108, ARIA16).
   */
  variant?: DrawerPanelVariant;
  /** Optional DOM id on the drawer container (used with aria-controls on trigger buttons). */
  id?: string;
  /** Optional decorative icon rendered before the heading title. */
  titleIcon?: React.ReactNode;
  /** Optional badge or metadata rendered next to the heading title. */
  titleBadge?: React.ReactNode;
  /** Optional secondary line rendered below the heading title. */
  subtitle?: React.ReactNode;
  /** Accessible label for the close button (default "Close drawer"). */
  closeLabel?: string;
  /** Optional custom icon for the close button. */
  closeIcon?: React.ReactNode;
  /** Optional className for the close IconButton. */
  closeButtonClassName?: string;
  /** Optional inline styles for the close IconButton. */
  closeButtonStyle?: React.CSSProperties;
  /** Optional className for the drawer container. */
  className?: string;
  /** Optional inline styles for the drawer container. */
  style?: React.CSSProperties;
  /** Optional className for the drawer header wrapper. */
  headerClassName?: string;
  /** Optional inline styles for the drawer header wrapper. */
  headerStyle?: React.CSSProperties;
  /** Optional className for the <h2> heading element. */
  titleClassName?: string;
  /** Optional inline styles for the <h2> heading element. */
  titleStyle?: React.CSSProperties;
  /** Dismiss drawer on Escape key (default true). */
  closeOnEscape?: boolean;
  /** Optional ref to focus on open instead of the drawer container. */
  initialFocusRef?: React.RefObject<HTMLElement | null>;
  /** Optional explicit ref to restore focus to on close. */
  returnFocusRef?: React.RefObject<HTMLElement | null>;
  /** Optional fallback ref if returnFocusRef and captured trigger are disconnected on close. */
  fallbackFocusRef?: React.RefObject<HTMLElement | null>;
  /** Optional wrapper renderer (e.g., @xyflow/react Panel) rendered only while open. */
  renderWrapper?: (content: React.ReactNode) => React.ReactNode;
  /** Optional exclusive overlay slot name (e.g. "right-rail") preventing overlapping drawers in the same slot. */
  slot?: string;
  /** Optional coordinated open-state callback invoked when the drawer transitions open/closed. */
  onOpenChange?: (open: boolean) => void;
  /** Drawer body content. */
  children: React.ReactNode;
}

export function DrawerPanel({
  open,
  onClose,
  title,
  variant = "dialog",
  id,
  titleIcon,
  titleBadge,
  subtitle,
  closeLabel = "Close drawer",
  closeIcon,
  closeButtonClassName,
  closeButtonStyle,
  className,
  style,
  headerClassName,
  headerStyle,
  titleClassName,
  titleStyle,
  closeOnEscape = true,
  initialFocusRef,
  returnFocusRef,
  fallbackFocusRef,
  renderWrapper,
  slot,
  onOpenChange,
  children,
}: DrawerPanelProps) {
  const headingId = useId();
  const stackId = useId();
  const containerRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;
  const onOpenChangeRef = useRef(onOpenChange);
  onOpenChangeRef.current = onOpenChange;
  const prevOpenRef = useRef(open);

  useDrawerFocus({
    open,
    containerRef,
    initialFocusRef,
    returnFocusRef,
    fallbackFocusRef,
  });

  useEffect(() => {
    if (prevOpenRef.current !== open) {
      prevOpenRef.current = open;
      onOpenChangeRef.current?.(open);
    }
  }, [open]);

  useEffect(() => {
    if (!open || !slot) {
      return;
    }

    claimOverlaySlot(slot, stackId, () => onCloseRef.current());

    return () => {
      releaseOverlaySlot(slot, stackId);
    };
  }, [open, slot, stackId]);

  useEffect(() => {
    if (!open || !closeOnEscape) {
      return;
    }

    registerOpenDrawer({
      id: stackId,
      slot,
      getElement: () => containerRef.current,
      onClose: () => onCloseRef.current(),
    });

    return () => {
      unregisterOpenDrawer(stackId);
    };
  }, [open, closeOnEscape, stackId, slot]);

  if (!open) {
    return null;
  }

  const containerClasses = className ? `vibe-drawer-panel ${className}` : "vibe-drawer-panel";

  const headerContent = (
    <div
      className={headerClassName}
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: subtitle ? "flex-start" : "center",
        ...headerStyle,
      }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0 }}>
        <div style={{ display: "flex", alignItems: "center", gap: subtitle ? 6 : 8 }}>
          {titleIcon && (
            <span aria-hidden="true" style={{ display: "inline-flex", alignItems: "center" }}>
              {titleIcon}
            </span>
          )}
          <h2
            id={headingId}
            className={titleClassName}
            style={{
              margin: 0,
              fontSize: "13px",
              fontWeight: 600,
              letterSpacing: "-0.01em",
              ...titleStyle,
            }}
          >
            {title}
          </h2>
          {titleBadge}
        </div>
        {subtitle}
      </div>

      <IconButton
        label={closeLabel}
        className={closeButtonClassName}
        style={closeButtonStyle}
        onClick={onClose}
        icon={closeIcon ?? <X size={15} />}
      />
    </div>
  );

  const drawerNode =
    variant === "complementary" ? (
      <aside
        ref={(node) => {
          containerRef.current = node;
        }}
        id={id}
        aria-labelledby={headingId}
        tabIndex={-1}
        className={containerClasses}
        style={style}
      >
        {headerContent}
        {children}
      </aside>
    ) : (
      <div
        ref={(node) => {
          containerRef.current = node;
        }}
        id={id}
        role="dialog"
        aria-modal="false"
        aria-labelledby={headingId}
        tabIndex={-1}
        className={containerClasses}
        style={style}
      >
        {headerContent}
        {children}
      </div>
    );

  return renderWrapper ? renderWrapper(drawerNode) : drawerNode;
}
