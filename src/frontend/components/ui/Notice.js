// A message inside a page: what went wrong and what to do next ("error"), or a plain note
// ("info"). Errors are announced to screen readers as soon as they appear (role="alert").
export default function Notice({ tone = "info", title, children, action }) {
  const error = tone === "error";
  return (
    <div
      role={error ? "alert" : "status"}
      className={`flex flex-col gap-2 rounded-md border bg-raised p-4 ${error ? "border-red" : "border-line"}`}
    >
      {title && <p className={`text-body font-semibold ${error ? "text-red" : "text-ink"}`}>{title}</p>}
      {children && <div className="text-body text-grey">{children}</div>}
      {action && <div className="pt-1">{action}</div>}
    </div>
  );
}
