// The item page's discussion: what people said about it on other sites (Hacker News, Bluesky),
// opened by Gemini's summary of how they reacted. Shown only when the item has posts. It loads
// after the page (app/items/[id]/discussion/route.js), so the page never waits for it; when the
// summary isn't written yet, it asks for it once (the first reader's visit) and shows it when done.
// Posts are other people's text: shown as plain text, never as math or HTML, and linked only to
// http(s) addresses.
"use client";

import { useEffect, useState } from "react";
import { Icon, Skeleton } from "@/components/ui";

// "12 Oct 2026". UTC: the date is the site's, not the reader's.
const DAY = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const web = (url) => /^https?:\/\//i.test(url ?? "");
const count = (n, word) => n > 0 && `${n} ${word}${n === 1 ? "" : "s"}`; // none, or null: the site has none

export default function Discussion({ itemId }) {
  const [found, setFound] = useState(null); // the API's answer: { summary, pending, posts }

  useEffect(() => {
    const path = `/items/${encodeURIComponent(itemId)}/discussion`;
    const load = (method) => fetch(path, { method }).then((res) => (res.ok ? res.json() : null)).catch(() => null);
    let live = true; // the reader may leave first
    load("GET").then((first) => {
      if (!live || !first) return;
      setFound(first);
      if (first.pending) {
        // Once asked, never pending again on this page: another call may be writing it, or
        // Gemini failed; the next visit shows it.
        load("POST").then((written) => live && setFound({ ...(written ?? first), pending: false }));
      }
    });
    return () => { live = false; };
  }, [itemId]);

  if (!found?.posts?.length) {
    return null; // no posts, or not loaded yet: no section
  }
  return (
    <section aria-labelledby="discussion" className="flex flex-col">
      <h2 id="discussion" className="mb-2 text-title font-semibold">Discussion</h2>
      {found.summary && <p className="mb-3 max-w-[68ch]">{found.summary}</p>}
      {found.pending && (
        <div className="mb-3 flex max-w-[68ch] flex-col gap-2" role="status" aria-label="Summarising how people reacted">
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-2/3" />
        </div>
      )}
      <ul className="border-b border-line">
        {found.posts.map((post) => (
          <li key={post.id} className="flex flex-col gap-1 border-t border-line py-3">
            <p className="text-meta text-grey">
              {[post.source_name, post.author, count(post.points, post.source === "hn" ? "point" : "like"),
                count(post.comments, "comment"), DAY.format(new Date(post.published_at))].filter(Boolean).join(" · ")}
            </p>
            {post.title && <p className="font-semibold">{post.title}</p>}
            {post.text && <p className="max-w-[68ch] whitespace-pre-line break-words">{post.text}</p>}
            {web(post.url) && (
              <a href={post.url} target="_blank" rel="noreferrer nofollow" className="inline-flex items-center gap-1 self-start text-meta text-grey underline hover:text-ink">
                Open on {post.source_name} <Icon name="external" size={12} />
              </a>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
