// What the front page shows while its picks load (Home.js's <Suspense>). Most loads take a
// fraction of a second: the page's shape in grey (children). A digest being built takes longer
// (a first front page, or the model that reads the user's research waking up): after a second,
// the words say so, in the landing headline's font and flicker.
// "use client": the second is counted in the browser.
"use client";

import { useEffect, useState } from "react";
import PixelHeadline from "@/components/landing/PixelHeadline";

const PATIENCE = 1000; // ms of grey shapes before the words

export default function DigestLoading({ children }) {
  const [building, setBuilding] = useState(false);

  useEffect(() => {
    const timer = setTimeout(() => setBuilding(true), PATIENCE);
    return () => clearTimeout(timer);
  }, []);

  if (!building) return children;
  return (
    <div role="status" className="flex min-h-[60vh] items-center justify-center text-center">
      <PixelHeadline as="p" text="Your digest is being built" className="text-headline leading-tight text-ink sm:text-display" />
    </div>
  );
}
