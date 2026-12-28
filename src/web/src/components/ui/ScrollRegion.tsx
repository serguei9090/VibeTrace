import type React from "react";

type ScrollRegionBaseProps = Omit<
  React.ComponentPropsWithRef<"div">,
  "role" | "tabIndex" | "aria-label" | "aria-labelledby"
>;

export type ScrollRegionProps = ScrollRegionBaseProps &
  (
    | { "aria-label": string; "aria-labelledby"?: string }
    | { "aria-labelledby": string; "aria-label"?: string }
  );

/**
 * Keyboard-focusable named scroll region (`role="region"`, `tabIndex={0}`).
 *
 * Ensures read-only overflowing containers are reachable via `Tab` and
 * scrollable with arrow or `PageUp`/`PageDown` keys across Chromium, Firefox,
 * and WebKit (WCAG 2.2 SC 2.1.1 / G202, SC 2.4.7 / C45, SC 4.1.2 / ARIA14/ARIA16).
 */
export function ScrollRegion({ className, children, ...rest }: ScrollRegionProps) {
  const combinedClassName = className ? `vibe-scroll-region ${className}` : "vibe-scroll-region";

  return (
    // biome-ignore lint/a11y/useSemanticElements: explicit role="region" ensures consistent named scroll region semantics
    <div
      {...rest}
      role="region"
      // biome-ignore lint/a11y/noNoninteractiveTabindex: scrollable read-only region requires keyboard focus access (WCAG 2.2 SC 2.1.1)
      tabIndex={0}
      className={combinedClassName}
    >
      {children}
    </div>
  );
}
