// Once the front page is shown, asks the API to write the headlines and summaries it doesn't have
// yet (GET /digest's texts_pending), then reloads the page's data so they appear. The page never
// waits for Gemini: until then it shows each paper's title and its abstract's first sentence.
// One request for the whole page: with the product's model, 13 papers take ~25 s in one call;
// calls of 4 came back sooner (~17 s) but cost 1.75 times as much, and the page is usable meanwhile.
// "use client": it runs after the page is in the browser. It shows nothing itself.
"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { writeTexts } from "@/app/home/actions";

export default function WriteTexts({ ids }) {
  const router = useRouter();
  const asked = useRef(false); // once per page load, even when React runs effects twice

  useEffect(() => {
    if (asked.current || ids.length === 0) return;
    asked.current = true;
    writeTexts(ids).then((written) => {
      if (written > 0) router.refresh(); // re-renders on the server, keeps the scroll
    });
  }, [ids, router]);

  return null;
}
