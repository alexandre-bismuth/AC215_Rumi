// A pill that can be switched on and off: a topic to follow, a source filter. Pressed chips are
// filled with ink, not blue: blue is kept for the page's next action. `onClick` makes it a client
// control, so the page that uses it decides whether it is a server or a client component.
export default function Chip({ pressed = false, className = "", children, ...props }) {
  const look = pressed
    ? "border-ink bg-ink text-ground font-semibold"
    : "border-edge text-ink hover:border-ink";
  return (
    <button
      type="button"
      aria-pressed={pressed}
      className={`inline-flex h-10 items-center gap-2 rounded-full border px-4 text-body transition-colors ${look} ${className}`}
      {...props}
    >
      {children}
    </button>
  );
}
