// The app's buttons. One look per role (ui-direction.md):
// - primary: the page's next action, the only blue thing on screen (one per screen at most);
// - secondary: other actions, outlined;
// - quiet: text-only actions such as "More like this".
// With `href` it renders a link that looks like a button; otherwise a <button>.
import Link from "next/link";

const BASE =
  "inline-flex items-center justify-center gap-2 rounded-md font-sans text-body whitespace-nowrap " +
  "transition-colors disabled:cursor-not-allowed disabled:opacity-60";

const VARIANTS = {
  primary: "bg-blue text-ground font-semibold hover:bg-ink",
  secondary: "border border-edge text-ink hover:border-ink",
  quiet: "text-grey hover:text-ink",
};

const SIZES = {
  md: "h-11 px-5",
  sm: "h-9 px-3",
  none: "",
};

export function buttonClasses({ variant = "secondary", size, className = "" } = {}) {
  const sizing = SIZES[size ?? (variant === "quiet" ? "none" : "md")];
  return `${BASE} ${VARIANTS[variant]} ${sizing} ${className}`;
}

export default function Button({ variant, size, href, className, type = "button", ...props }) {
  const classes = buttonClasses({ variant, size, className });
  if (href) {
    return <Link href={href} className={classes} {...props} />;
  }
  return <button type={type} className={classes} {...props} />;
}
