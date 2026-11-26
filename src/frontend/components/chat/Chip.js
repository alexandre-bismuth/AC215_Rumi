// Small parts of the chat: a question to click, and a quiet text action. Focus shows as the site's
// blue ring (globals.css).

// A suggested or follow-up question: clicking it asks it.
export function QuestionChip({ children, onClick, disabled }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="rounded-2xl border border-edge px-3 py-2 text-left text-meta text-ink hover:border-ink disabled:opacity-50"
    >
      {children}
    </button>
  );
}

// A quiet action under an answer: Copy, Retry, Start over.
export function TextButton({ children, onClick, className = "" }) {
  return (
    <button type="button" onClick={onClick} className={`rounded text-meta text-grey hover:text-ink ${className}`}>
      {children}
    </button>
  );
}
