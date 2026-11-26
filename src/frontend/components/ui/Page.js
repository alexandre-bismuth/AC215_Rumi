// The width and side margins every screen uses: 1280 px at most, 40 px sides (16 on phones).
// `narrow` is for forms and reading (880 px), such as onboarding and the account page.
export default function Page({ narrow = false, className = "", children }) {
  return (
    <div className={`mx-auto w-full px-4 pt-8 pb-24 sm:px-10 ${narrow ? "max-w-[880px]" : "max-w-[1280px]"} ${className}`}>
      {children}
    </div>
  );
}

// A screen's title (serif, 32 px) and the line under it.
export function PageTitle({ children, lead }) {
  return (
    <div className="flex flex-col gap-2">
      <h1 className="font-serif text-headline font-normal leading-tight text-ink">{children}</h1>
      {lead && <p className="max-w-prose text-body text-grey">{lead}</p>}
    </div>
  );
}
