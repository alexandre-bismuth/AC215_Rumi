// Small text helpers for the home, Saved and search.

// "Friday 9 October", from the papers' day "2026-10-09". Read as UTC: the day is a date, not a
// moment, so it must not shift with the server's time zone.
export function dayName(isoDate) {
  const parts = new Intl.DateTimeFormat("en-GB", {
    weekday: "long", day: "numeric", month: "long", timeZone: "UTC",
  }).formatToParts(new Date(`${isoDate}T12:00:00Z`));
  const part = (type) => parts.find((p) => p.type === type).value;
  return `${part("weekday")} ${part("day")} ${part("month")}`;
}

const WORDS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten"];

// "Seven picks", "One pick", "13 picks": numbers to ten in words, as in running text.
export function countOf(n, noun) {
  return `${WORDS[n] ?? n} ${noun}${n === 1 ? "" : "s"}`;
}

// "Yanzhao Zhang and 11 others", "Ada Lovelace and Alan Turing", "DeepSeek-AI".
export function byline(authors) {
  if (authors.length <= 2) return authors.join(" and ");
  const others = authors.length - 1;
  return `${authors[0]} and ${others} other${others === 1 ? "" : "s"}`;
}

// The line above a paper's headline: its source and category, then who wrote it.
// "arXiv cs.CL, Yanzhao Zhang and 11 others".
export function metaLine(item) {
  const source = item.source === "arxiv" ? "arXiv" : item.source;
  return `${source} ${item.category}, ${byline(item.authors)}`;
}

// A paper's page (lane C), where its chat is.
export function paperHref(item) {
  return `/items/${item.id}`;
}

// "5 June 2025", from "2025-06-05": a paper's date, on Saved and in search results.
export function dateName(isoDate) {
  return new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" })
    .format(new Date(`${isoDate}T12:00:00Z`));
}
