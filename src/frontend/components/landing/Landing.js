// What a signed-out visitor sees at / (app/page.js), and anyone at /about: what Rumi is, one button
// to start, and a real front page Rumi made from the example day. The example is a file
// (example-day.json, made by src/api/example_front_page.py), so this page never calls the API: it
// shows even when the API is down, and a visitor can only ever see the example day. A paper's
// figure loads from arXiv, as on the signed-in front page; a paper without one is a text story.
import { Button, Page } from "@/components/ui";
import PaperFigure from "@/components/home/PaperFigure";
import MathText from "@/components/MathText";
import example from "./example-day.json";
import PixelHeadline from "./PixelHeadline";

// "arXiv cs.CL, Han Luo and 7 others"
function meta(item) {
  const others = item.other_authors === 1 ? "1 other" : `${item.other_authors} others`;
  return `arXiv ${item.category}, ${item.first_author}${item.other_authors ? ` and ${others}` : ""}`;
}

// Each title opens the paper on arXiv: Rumi's own paper pages need a sign-in.
function Title({ item, className }) {
  return (
    <a href={item.url} className={`text-ink no-underline hover:text-blue ${className}`}>
      <MathText text={item.title} />
    </a>
  );
}

// As the signed-in front page's lead story (components/home/LeadStory.js): the paper's figure on
// the left, or, for a paper without one, its headline there.
function Lead({ item }) {
  const hasFigure = Boolean(item.figures[0]?.url);
  const headline = (
    <div className="flex flex-col gap-3">
      <p className="text-meta text-grey">Top pick. {meta(item)}</p>
      {/* 32 px from a tablet up; on a phone a paper's long title would fill the screen. */}
      <h3 className="font-serif text-title font-semibold leading-snug sm:text-headline sm:leading-tight">
        <Title item={item} />
      </h3>
    </div>
  );
  return (
    <article className="grid min-w-0 flex-[999_1_640px] gap-5 rounded border border-line p-4 sm:gap-7 sm:p-6 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
      {hasFigure ? <PaperFigure item={item} className="h-64 sm:h-80 lg:h-auto lg:min-h-72" /> : headline}
      <div className="flex flex-col gap-3">
        {hasFigure && headline}
        <p className="text-body text-ink"><MathText text={item.summary} /></p>
        <p className="rounded bg-raised px-3 py-2.5 text-body text-ink">You follow {item.topic}.</p>
      </div>
    </article>
  );
}

function Card({ item }) {
  return (
    <article className="flex flex-col gap-2.5 border-r border-b border-line p-5">
      <PaperFigure item={item} className="h-36" />
      <p className="text-meta text-grey">{meta(item)}</p>
      <h4 className="text-title font-semibold leading-snug">
        <Title item={item} />
      </h4>
      <p className="text-body text-grey"><MathText text={item.summary} /></p>
      <p className="mt-auto text-meta text-grey">{item.topic}</p>
    </article>
  );
}

export default function Landing() {
  const [lead, ...rest] = example.items;
  return (
    <Page>
      <section className="flex max-w-3xl flex-col items-start gap-5 py-10 sm:py-16">
        {/* 48 px from a tablet up; 32 px on a phone. */}
        <PixelHeadline text="Today’s hottest signals, without the clutter, picked for you." className="text-headline leading-tight text-ink sm:text-display" />
        <p className="max-w-prose text-title text-grey">
          Tell Rumi what you work on. Each morning it reads the new papers and gives you a front
          page: the few closest to your work, and why each one is there.
        </p>
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
          <Button href="/signin" variant="primary">Build my digest</Button>
          <span className="text-meta text-grey">Free. Sign in with Google or GitHub.</span>
        </div>
      </section>

      <section aria-labelledby="example-title" className="border-t border-line pt-10">
        <h2 id="example-title" className="text-body font-semibold text-ink">A real front page, from the example day</h2>

        <div className="mt-8 flex flex-wrap gap-8">
          <Lead item={lead} />
          <aside aria-labelledby="topics-title" className="flex min-w-0 flex-[1_1_260px] flex-col gap-4">
            <h3 id="topics-title" className="text-body font-semibold">Your topics that day</h3>
            <ul className="border-b border-line">
              {example.topics.map((topic) => (
                <li key={topic.name} className="flex justify-between border-t border-line py-3">
                  <span>{topic.name}</span>
                  <span className="text-grey">{topic.count}</span>
                </li>
              ))}
            </ul>
          </aside>
        </div>

        <h3 className="mt-12 text-body font-semibold">More picks</h3>
        <div className="mt-4 grid border-t border-l border-line sm:grid-cols-2 lg:grid-cols-3">
          {rest.map((item) => <Card key={item.id} item={item} />)}
        </div>
      </section>

      <section className="mt-16 flex flex-col items-start gap-4 border-t border-line pt-10">
        <h2 className="font-serif text-headline font-normal leading-tight">Your own front page, every morning.</h2>
        <p className="max-w-prose text-body text-grey">
          Describe your research in a few sentences, pick your topics, and Rumi ranks each day’s
          papers against them. Ask about any paper and save the ones you want to keep. An email on
          Mondays and Fridays is coming soon.
        </p>
        <Button href="/signin" variant="secondary">Build my digest</Button>
      </section>
    </Page>
  );
}
