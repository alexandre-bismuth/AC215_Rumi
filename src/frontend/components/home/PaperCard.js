// One paper in a grid: the front page's "More for you", Saved and search results. Its figure on
// top when it has one; otherwise a text story. `footnote` is the line at the bottom: why it is
// on the front page, or for Saved and search, the paper's date.
import Link from "next/link";
import MathText from "@/components/MathText";
import PendingHint from "@/components/PendingHint";
import { Skeleton } from "@/components/ui";
import MoreLess from "./MoreLess";
import PaperFigure from "./PaperFigure";
import SaveButton from "./SaveButton";
import { capitalized, noun } from "@/lib/format";
import { fromDay, metaLine, paperHref } from "./format";

// today: the front page's day, so an older pick says which day it is from (none elsewhere).
export default function PaperCard({ item, footnote = item.why, today }) {
  return (
    <article className="-mt-px -ml-px flex min-w-0 flex-col gap-2.5 border border-line p-5">
      <PaperFigure item={item} className="h-40" />
      <p className="text-meta text-grey">{fromDay(item, today)}{metaLine(item)}</p>
      <h3 className="text-title font-semibold leading-snug text-balance">
        <Link href={paperHref(item)} className="text-ink no-underline hover:text-blue">
          <MathText text={item.headline} />
          <PendingHint />
        </Link>
      </h3>
      <p className="line-clamp-3 text-body text-grey">
        <MathText text={item.summary} />
      </p>
      {item.headline !== item.title && (
        <p className="line-clamp-2 text-meta text-grey">
          {capitalized(noun(item))}: <MathText text={item.title} />
        </p>
      )}
      <div className="mt-auto flex flex-col gap-1 pt-2">
        {footnote && <p className="text-meta text-grey"><MathText text={footnote} /></p>}
        <div className="flex items-center justify-between gap-3">
          <MoreLess itemId={item.id} vote={item.vote} />
          <SaveButton itemId={item.id} saved={item.saved} compact />
        </div>
      </div>
    </article>
  );
}

// Cards side by side, as many columns as fit: 1 on phones, 2, then 3. Each card draws its own
// frame, pulled 1 px up and left onto its neighbours' so shared lines don't double.
export function PaperGrid({ items, footnote, today }) {
  return (
    <div className="grid pt-px pl-px sm:grid-cols-2 lg:grid-cols-3">
      {items.map((item) => (
        <PaperCard key={item.id} item={item} today={today} {...(footnote && { footnote: footnote(item) })} />
      ))}
    </div>
  );
}

// A grid's shape while its papers load.
export function GridSkeleton() {
  return (
    <div role="status" className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
      <span className="sr-only">Loading items</span>
      <Skeleton className="h-56" />
      <Skeleton className="h-56" />
      <Skeleton className="h-56" />
    </div>
  );
}
