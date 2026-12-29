import { X } from "lucide-react";
import type React from "react";
import { useEffect, useId, useRef } from "react";
import { IconButton } from "./IconButton";
import { useDrawerFocus } from "./useDrawerFocus";

export type DrawerPanelVariant = "dialog" | "complementary";

interface RegisteredDrawer {
  id: string;
  getElement: () => HTMLElement | null;
  onClose: () => void;
}

const openDrawerStack: RegisteredDrawer[] = [];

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
  /** Optional responsive width token (sets --drawer-width CSS custom property). */
  width?: string;
  /** Optional responsive max-width token (sets --drawer-max-width CSS custom property). */
  maxWidth?: string;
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
  /** Optional pinned sub-header content rendered directly below the drawer header and above the scrollable body. */
  subHeader?: React.ReactNode;
  /** Optional className for the scrollable drawer body wrapper. */
  bodyClassName?: string;
  /** Optional inline styles for the scrollable drawer body wrapper. */
  bodyStyle?: React.CSSProperties;
  /** Optional ref for the scrollable drawer body element. */
  bodyRef?: React.Ref<HTMLDivElement>;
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
  width,
  maxWidth,
  className,
  style,
  headerClassName,
  headerStyle,
  titleClassName,
  titleStyle,
  subHeader,
  bodyClassName,
  bodyStyle,
  bodyRef,
  closeOnEscape = true,
  initialFocusRef,
  returnFocusRef,
  fallbackFocusRef,
  renderWrapper,
  children,
}: DrawerPanelProps) {
  const headingId = useId();
  const stackId = useId();
  const containerRef = useRef<HTMLElement | null>(null);
  const onCloseRef = useRef(onClose);
  onCloseRef.current = onClose;

  useDrawerFocus({
    open,
    containerRef,
    initialFocusRef,
    returnFocusRef,
    fallbackFocusRef,
  });

  useEffect(() => {
    if (!open || !closeOnEscape) {
      return;
    }

    registerOpenDrawer({
      id: stackId,
      getElement: () => containerRef.current,
      onClose: () => onCloseRef.current(),
    });

    return () => {
      unregisterOpenDrawer(stackId);
    };
  }, [open, closeOnEscape, stackId]);

  if (!open) {
    return null;
  }

  const containerClasses = className ? `vibe-drawer-panel ${className}` : "vibe-drawer-panel";
  const drawerTokenStyle: React.CSSProperties & {
    "--drawer-width"?: string;
    "--drawer-max-width"?: string;
  } = {
    ...(width ? { "--drawer-width": width } : {}),
    ...(maxWidth ? { "--drawer-max-width": maxWidth } : {}),
    ...style,
  };

  const headerContent = (
    <div
      className={headerClassName}
      style={{
        display: "flex",
        justifyContent: "space-between",
        alignItems: subtitle ? "flex-start" : "center",
        gap: 8,
        minWidth: 0,
        flexShrink: 0,
        ...headerStyle,
      }}
    >
      <div style={{ display: "flex", flexDirection: "column", gap: 2, minWidth: 0, flex: 1 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            flexWrap: "wrap",
            gap: subtitle ? 6 : 8,
            minWidth: 0,
          }}
        >
          {titleIcon && (
            <span
              aria-hidden="true"
              style={{ display: "inline-flex", alignItems: "center", flexShrink: 0 }}
            >
              {titleIcon}
            </span>
          )}
          <h2
            id={headingId}
            className={titleClassName}
            style={{
              margin: 0,
              fontSize: "0.8125rem",
              fontWeight: 600,
              letterSpacing: "-0.01em",
              overflowWrap: "anywhere",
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
        style={{ flexShrink: 0, ...closeButtonStyle }}
        onClick={onClose}
        icon={closeIcon ?? <X size={15} />}
      />
    </div>
  );

  const bodyClasses = bodyClassName ? `vibe-drawer-body ${bodyClassName}` : "vibe-drawer-body";
  const bodyContent = (
    <div
      ref={bodyRef}
      className={bodyClasses}
      style={{
        flex: 1,
        minHeight: 0,
        display: "flex",
        flexDirection: "column",
        overflowY: "auto",
        overflowX: "hidden",
        ...bodyStyle,
      }}
    >
      {children}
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
        style={drawerTokenStyle}
      >
        {headerContent}
        {subHeader}
        {bodyContent}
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
        style={drawerTokenStyle}
      >
        {headerContent}
        {subHeader}
        {bodyContent}
      </div>
    );

  return renderWrapper ? renderWrapper(drawerNode) : drawerNode;
}
