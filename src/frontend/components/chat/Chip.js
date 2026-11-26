// Small shared pieces of the chat: the focus ring, a question chip and a text button.

// Keyboard focus, visible on every control: blue, the theme's colour for focus (ui-direction.md).
export const focusRing =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue";

// A suggested or follow-up question: clicking it asks it.
export function QuestionChip({ children, onClick, disabled }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className={`rounded-2xl border border-edge px-3 py-2 text-left text-meta hover:border-ink disabled:opacity-50 ${focusRing}`}
    >
      {children}
    </button>
  );
}

// A quiet action under an answer: Copy, Retry, Start over.
export function TextButton({ children, onClick, className = "" }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded text-meta text-grey hover:text-ink ${focusRing} ${className}`}
    >
      {children}
    </button>
  );
}
