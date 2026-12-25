import type React from "react";
import { AccessibleTabPanel } from "./AccessibleTabs";

export type WorkspaceShellLayout = "document" | "canvas";

export interface WorkspaceShellProps {
  /** Accessible name for the <main> landmark. */
  label: string;
  /** Tab panel DOM id (e.g. from getTabPanelElementId). */
  panelId: string;
  /** Tab DOM id referenced by aria-labelledby (e.g. from getTabElementId). */
  labelledBy: string;
  /**
   * Layout mode:
   * - "document": Responsive workspace shell that preserves desktop density and unlocks vertical
   *   document scrolling on narrow viewports (WCAG 2.2 SC 1.4.10 Reflow).
   * - "canvas": Viewport-locked 2D canvas container for exempt diagrams such as Map Room
   *   (WCAG 2.2 SC 1.4.10 Note 2).
   */
  layout?: WorkspaceShellLayout;
  /** Optional className for the outer <main> landmark. */
  className?: string;
  /** Optional inline styles for the outer <main> landmark. */
  style?: React.CSSProperties;
  /** Optional className for the inner AccessibleTabPanel. */
  panelClassName?: string;
  /** Optional inline styles for the inner AccessibleTabPanel. */
  panelStyle?: React.CSSProperties;
  /** Workspace contents. */
  children: React.ReactNode;
}

export function WorkspaceShell({
  label,
  panelId,
  labelledBy,
  layout = "document",
  className,
  style,
  panelClassName,
  panelStyle,
  children,
}: WorkspaceShellProps) {
  const mainClasses = ["vibe-workspace-shell", `vibe-workspace-shell--${layout}`, className]
    .filter(Boolean)
    .join(" ");

  const innerPanelClasses = [
    "vibe-workspace-panel",
    `vibe-workspace-panel--${layout}`,
    panelClassName,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <main aria-label={label} className={mainClasses} style={style}>
      <AccessibleTabPanel
        id={panelId}
        labelledBy={labelledBy}
        className={innerPanelClasses}
        style={panelStyle}
      >
        {children}
      </AccessibleTabPanel>
    </main>
  );
}
