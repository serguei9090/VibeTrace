import type React from "react";
import { useId, useRef } from "react";

export interface TabItem<T extends string> {
  id: T;
  label: React.ReactNode;
  className?: string;
  activeClassName?: string;
  style?: React.CSSProperties;
}

export interface AccessibleTabsProps<T extends string> {
  /** Accessible label for the tablist (aria-label). */
  label: string;
  tabs: TabItem<T>[];
  activeId: T;
  onChange: (id: T) => void;
  /** Optional deterministic prefix for tab and tabpanel IDs so panels in parent components can link via aria-controls/aria-labelledby. */
  idPrefix?: string;
  /** Set to true when all tab panels remain mounted in the DOM so inactive tabs may also emit aria-controls. Defaults to false for lazily mounted panels. */
  mountAllPanels?: boolean;
  className?: string;
  style?: React.CSSProperties;
  tabClassName?: string;
  activeTabClassName?: string;
  tabStyle?: React.CSSProperties;
}

export function getTabElementId(prefix: string, tabId: string): string {
  return `${prefix}-tab-${tabId}`;
}

export function getTabPanelElementId(prefix: string, tabId: string): string {
  return `${prefix}-panel-${tabId}`;
}

export function AccessibleTabs<T extends string>({
  label,
  tabs,
  activeId,
  onChange,
  idPrefix,
  mountAllPanels = false,
  className,
  style,
  tabClassName = "vibe-segment-btn",
  activeTabClassName = "active",
  tabStyle,
}: AccessibleTabsProps<T>) {
  const generatedPrefix = useId();
  const prefix = idPrefix ?? generatedPrefix;
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>, index: number) => {
    let nextIndex: number | null = null;
    if (e.key === "ArrowRight") {
      nextIndex = (index + 1) % tabs.length;
    } else if (e.key === "ArrowLeft") {
      nextIndex = (index - 1 + tabs.length) % tabs.length;
    } else if (e.key === "Home") {
      nextIndex = 0;
    } else if (e.key === "End") {
      nextIndex = tabs.length - 1;
    }

    if (nextIndex !== null && tabs[nextIndex]) {
      e.preventDefault();
      onChange(tabs[nextIndex].id);
      tabRefs.current[nextIndex]?.focus();
    }
  };

  return (
    <div role="tablist" aria-label={label} className={className} style={style}>
      {tabs.map((tab, index) => {
        const isSelected = tab.id === activeId;
        const baseClass = tab.className ?? tabClassName;
        const activeClass = tab.activeClassName ?? activeTabClassName;
        const combinedClass = isSelected ? `${baseClass} ${activeClass}`.trim() : baseClass;

        return (
          <button
            key={tab.id}
            ref={(el) => {
              tabRefs.current[index] = el;
            }}
            type="button"
            role="tab"
            id={getTabElementId(prefix, tab.id)}
            aria-selected={isSelected}
            aria-controls={
              isSelected || mountAllPanels ? getTabPanelElementId(prefix, tab.id) : undefined
            }
            tabIndex={isSelected ? 0 : -1}
            className={combinedClass}
            style={{ ...tabStyle, ...tab.style }}
            onClick={() => onChange(tab.id)}
            onKeyDown={(e) => handleKeyDown(e, index)}
          >
            {tab.label}
          </button>
        );
      })}
    </div>
  );
}

export interface AccessibleTabPanelProps extends React.HTMLAttributes<HTMLDivElement> {
  id: string;
  labelledBy: string;
  /** When true, makes the tabpanel keyboard-focusable (`tabIndex={0}`) for keyboard scrolling without nesting a redundant region landmark. */
  scrollable?: boolean;
}

export function AccessibleTabPanel({
  id,
  labelledBy,
  scrollable = false,
  className,
  tabIndex,
  children,
  ...rest
}: AccessibleTabPanelProps) {
  const resolvedTabIndex = scrollable ? (tabIndex ?? 0) : tabIndex;
  const combinedClassName = scrollable
    ? className
      ? `vibe-scroll-region ${className}`
      : "vibe-scroll-region"
    : className;

  return (
    <div
      role="tabpanel"
      id={id}
      aria-labelledby={labelledBy}
      tabIndex={resolvedTabIndex}
      className={combinedClassName}
      {...rest}
    >
      {children}
    </div>
  );
}
