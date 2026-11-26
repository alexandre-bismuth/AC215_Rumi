// The look of the plain-text pages (/privacy, /terms, /about): one reading column, short parts with
// their own heading, lists with bullets back (Tailwind's reset removes them).
import { Page, PageTitle } from "@/components/ui";

export default function Prose({ title, lead, children }) {
  return (
    <Page narrow>
      <PageTitle lead={lead}>{title}</PageTitle>
      <div className="mt-8 flex max-w-prose flex-col">{children}</div>
    </Page>
  );
}

export function Part({ title, children }) {
  return (
    <section className="flex flex-col gap-3 border-t border-line py-6 text-body text-grey [&_a]:text-ink [&_a]:underline [&_strong]:font-semibold [&_strong]:text-ink [&_ul]:flex [&_ul]:list-disc [&_ul]:flex-col [&_ul]:gap-1.5 [&_ul]:pl-5">
      <h2 className="text-title font-semibold text-ink">{title}</h2>
      {children}
    </section>
  );
}
