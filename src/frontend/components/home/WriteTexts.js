// Once the front page is shown, asks the API to write the headlines and summaries it doesn't have
// yet (GET /digest's texts_pending), then reloads the page's data so they appear. The page never
// waits for Gemini: until then it shows each paper's title and its abstract's first sentence.
// Batches of 4 at once: Gemini's thinking makes one call of 13 papers take ~25 s.
// "use client": it runs after the page is in the browser. It shows nothing itself.
"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { writeTexts } from "@/app/home/actions";

const BATCH = 4;

export default function WriteTexts({ ids }) {
  const router = useRouter();
  const asked = useRef(false); // once per page load, even when React runs effects twice

  useEffect(() => {
    if (asked.current || ids.length === 0) return;
    asked.current = true;
    const batches = [];
    for (let i = 0; i < ids.length; i += BATCH) batches.push(ids.slice(i, i + BATCH));
    Promise.all(batches.map(writeTexts)).then((written) => {
      if (written.some((n) => n > 0)) router.refresh(); // re-renders on the server, keeps scroll
    });
  }, [ids, router]);

  return null;
}
