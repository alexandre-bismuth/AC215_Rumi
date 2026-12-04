// The front page's first pick: the biggest headline, with everything needed to decide on it.
// With a figure, the figure on the left and the story on the right; without one, the headline
// takes the figure's place and the rest sits beside it.
import Link from "next/link";
import MathText from "@/components/MathText";
import PendingHint from "@/components/PendingHint";
import { Button } from "@/components/ui";
import MoreLess from "./MoreLess";
import PaperFigure from "./PaperFigure";
import SaveButton from "./SaveButton";
import { capitalized, noun } from "@/lib/format";
import { fromDay, metaLine, paperHref } from "./format";

// today: the front page's day, so an older pick says which day it is from.
export default function LeadStory({ item, today }) {
  const hasFigure = Boolean(item.figures?.[0]?.url);
  const headline = (
    <div className="flex flex-col gap-3">
      <p className="text-meta text-grey">Top pick for you. {fromDay(item, today)}{metaLine(item)}</p>
      <h2 className="font-serif text-headline font-semibold leading-tight text-balance">
        <Link href={paperHref(item)} className="text-ink no-underline hover:text-blue">
          <MathText text={item.headline} />
          <PendingHint />
        </Link>
      </h2>
      <p className="text-body text-ink">
        <MathText text={item.summary} />
      </p>
    </div>
  );

  return (
    <article className="grid min-w-0 gap-7 rounded-sm border border-line p-5 sm:p-6 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
      {hasFigure ? <PaperFigure item={item} className="h-64 sm:h-80 lg:h-auto lg:min-h-80" /> : headline}
      <div className="flex flex-col gap-3">
        {hasFigure && headline}
        {/* The item's own title, unless the headline is still that title. */}
        {item.headline !== item.title && (
          <p className="text-meta text-grey">
            {capitalized(noun(item))}: <MathText text={item.title} />
          </p>
        )}
        {item.why && (
          <p className="rounded-sm bg-raised px-3 py-2.5 text-body text-ink">
            <MathText text={item.why} />
          </p>
        )}
        <div className="mt-auto flex flex-wrap items-center gap-2 pt-2">
          <Button href={paperHref(item)} variant="primary">Ask about this {noun(item)}</Button>
          <SaveButton itemId={item.id} saved={item.saved} />
        </div>
        <MoreLess itemId={item.id} vote={item.vote} />
      </div>
    </article>
  );
}
