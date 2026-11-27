// What a page shows when it has nothing to list: what this place is for, and the one action
// that fills it ("Describe your research", "Browse topics").
export default function EmptyState({ title, children, action }) {
  return (
    <div className="flex flex-col items-start gap-3 rounded-md border border-line px-6 py-10">
      <h2 className="font-serif text-title font-semibold text-ink">{title}</h2>
      {children && <div className="max-w-prose text-body text-grey">{children}</div>}
      {action}
    </div>
  );
}
