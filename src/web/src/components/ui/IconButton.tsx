import type React from "react";

export interface IconButtonProps
  extends Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "aria-label" | "children"> {
  /** Required accessible name announced by assistive technology (WCAG 2.2 SC 4.1.2). */
  label: string;
  /** Decorative icon element; automatically hidden from assistive technology via aria-hidden. */
  icon: React.ReactNode;
  /** Optional toggle pressed state (aria-pressed). */
  pressed?: boolean;
  /** Optional disclosure expanded state (aria-expanded). */
  expanded?: boolean;
  /** Optional controlled element ID (aria-controls). */
  controls?: string;
  /** Optional popup indicator (aria-haspopup). */
  haspopup?: React.AriaAttributes["aria-haspopup"];
  ref?: React.Ref<HTMLButtonElement>;
}

export function IconButton({
  label,
  icon,
  pressed,
  expanded,
  controls,
  haspopup,
  title,
  type = "button",
  className,
  ref,
  ...rest
}: IconButtonProps) {
  const classes = className ? `vibe-icon-btn ${className}` : "vibe-icon-btn";
  return (
    <button
      ref={ref}
      type={type}
      aria-label={label}
      aria-pressed={pressed}
      aria-expanded={expanded}
      aria-controls={controls}
      aria-haspopup={haspopup}
      title={title ?? label}
      className={classes}
      {...rest}
    >
      <span
        aria-hidden="true"
        style={{ display: "inline-flex", alignItems: "center", justifyContent: "center" }}
      >
        {icon}
      </span>
    </button>
  );
}
