// A paper's first figure, when the API has one (ADR 0046). Papers without one show no image
// area at all: their card is a text story, a finished look rather than an empty box.
// A plain <img>: the browser loads it from arXiv's own address. next/image would fetch and serve
// it from our server, which is a copy (ADR 0046). Figures are drawn for white paper, often with
// transparent backgrounds, so they sit on a white plate: around a figure of another shape, the
// plate reads as the figure's own margin. (Its real edge colour can't be read: arXiv's images
// don't allow other sites to read their pixels.)
import { noun } from "@/lib/format";

export default function PaperFigure({ item, className = "" }) {
  const figure = item.figures?.[0];
  if (!figure?.url) return null;
  const caption = figure.caption ? `: ${figure.caption.slice(0, 200)}` : "";
  return (
    <div className={`overflow-hidden rounded-sm bg-paper p-2 ${className}`}>
      {/* eslint-disable-next-line @next/next/no-img-element -- see above */}
      <img
        src={figure.url}
        alt={`Figure 1 of the ${noun(item)}${caption}`}
        loading="lazy"
        className="size-full object-contain"
      />
    </div>
  );
}
