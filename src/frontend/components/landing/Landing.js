// What a signed-out visitor sees at / (app/page.js), and anyone at /about: what Rumi is, one button
// to start, and a real front page Rumi made from the example day. `children` go at the end (/about). The example is a file (example-day.json, made by
// src/api/example_front_page.py), so this page never calls the API: it shows even when the API is
// down, and a visitor can only ever see the example day.
import { Button, Page } from "@/components/ui";
import MathText from "@/components/MathText";
import example from "./example-day.json";

// "Friday 9 October 2026", in English whatever the server's language. Noon UTC: the same date in
// every time zone.
const day = new Date(`${example.day}T12:00:00Z`).toLocaleDateString("en-GB", {
  weekday: "long", day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
});

// "arXiv cs.CL, Han Luo and 7 others"
function meta(item) {
  const others = item.other_authors === 1 ? "1 other" : `${item.other_authors} others`;
  return `arXiv ${item.category}, ${item.first_author}${item.other_authors ? ` and ${others}` : ""}`;
}

// The space for the paper's first figure. The example day has no figures yet (ADR 0049): a plain
// placeholder, never a stock image.
function Figure({ className }) {
  return (
    <div aria-hidden="true" className={`rounded-sm bg-raised bg-[repeating-linear-gradient(135deg,rgb(255_255_255/0.035)_0_2px,transparent_2px_12px)] ${className}`} />
  );
}

// Each title opens the paper on arXiv: Rumi's own paper pages need a sign-in.
function Title({ item, className }) {
  return (
    <a href={item.url} className={`text-ink no-underline hover:text-blue ${className}`}>
      <MathText text={item.title} />
    </a>
  );
}

function Lead({ item }) {
  return (
    <article className="grid min-w-0 flex-[999_1_640px] gap-5 rounded border border-line p-4 sm:gap-7 sm:p-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
      <Figure className="h-36 sm:h-auto sm:min-h-48 lg:min-h-72" />
      <div className="flex flex-col gap-3">
        <p className="text-meta text-grey">Top pick. {meta(item)}</p>
        {/* 32 px from a tablet up; on a phone a paper's long title would fill the screen. */}
        <h3 className="font-serif text-title font-semibold leading-snug sm:text-headline sm:leading-tight">
          <Title item={item} />
        </h3>
        <p className="text-body text-ink"><MathText text={item.summary} /></p>
        <p className="rounded bg-raised px-3 py-2.5 text-body text-ink">Why it’s here: they follow {item.topic}.</p>
      </div>
    </article>
  );
}

function Card({ item }) {
  return (
    <article className="flex flex-col gap-2.5 border-r border-b border-line p-5">
      <Figure className="h-36" />
      <p className="text-meta text-grey">{meta(item)}</p>
      <h4 className="text-title font-semibold leading-snug">
        <Title item={item} />
      </h4>
      <p className="text-body text-grey"><MathText text={item.summary} /></p>
      <p className="mt-auto text-meta text-grey">{item.topic}</p>
    </article>
  );
}

export default function Landing({ children }) {
  const [lead, ...rest] = example.items;
  return (
    <Page>
      <section className="flex max-w-3xl flex-col items-start gap-5 py-10 sm:py-16">
        <h1 className="font-serif text-headline font-normal leading-tight text-ink">
          Today’s arXiv papers, picked for your research.
        </h1>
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
        <p className="mt-1 max-w-prose text-body text-grey">
          What Rumi picked from the {example.papers} new papers of {day}, for a researcher who
          follows {example.topics.length} topics.
        </p>

        <div className="mt-8 flex flex-wrap gap-8">
          <Lead item={lead} />
          <aside aria-labelledby="topics-title" className="flex min-w-0 flex-[1_1_260px] flex-col gap-4">
            <h3 id="topics-title" className="text-body font-semibold">Their topics that day</h3>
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
          papers against them. Ask about any paper and save the ones you want to keep. A weekly
          email is coming soon.
        </p>
        <Button href="/signin" variant="secondary">Build my digest</Button>
      </section>
      {children}
    </Page>
  );
}
