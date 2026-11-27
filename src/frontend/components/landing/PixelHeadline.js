// The landing page's headline, in a pixel font (Geist Pixel), decoding in once as the page opens:
// each letter flickers through other letters, then settles, left to right.
// The real text is always in the page (screen readers, search engines, no JavaScript); the
// flicker is a copy laid over it. A letter only ever flickers through letters as wide as itself,
// so the copy wraps exactly like the text and nothing moves. Off for people who ask their system
// for less motion. "use client": the flicker runs in the browser.
"use client";

import { Geist_Pixel } from "next/font/google";
import { useEffect, useRef, useState } from "react";

// Loaded here, not in the layout, so only the pages that can show the landing (/ and /about)
// preload it (17 kB). block: until it arrives, the headline waits rather than showing another font
// first; so no fallback font is sized to match it.
const pixel = Geist_Pixel({
  weight: "400",
  subsets: ["latin"],
  display: "block",
  adjustFontFallback: false,
  variable: "--font-geist-pixel",
});

const GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789#%&*+=<>/?";
const DURATION = 900; // ms, from the first letter settling to the last
const TICK = 60; // ms between flickers

export default function PixelHeadline({ text, className = "" }) {
  const ref = useRef(null);
  const [copy, setCopy] = useState(null); // the flickering copy, or null once settled

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let frame;
    let stopped = false;
    document.fonts.ready.then(() => {
      if (stopped || !ref.current) return;
      // Each glyph's width in the font as drawn, so a letter is swapped only for its twins.
      const style = getComputedStyle(ref.current);
      const ctx = document.createElement("canvas").getContext("2d");
      ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
      const width = (ch) => ctx.measureText(ch).width.toFixed(2);
      const byWidth = new Map();
      for (const ch of GLYPHS) byWidth.set(width(ch), [...(byWidth.get(width(ch)) ?? []), ch]);
      const letters = [...text];
      const twins = letters.map((ch) => (ch === " " ? [ch] : byWidth.get(width(ch)) ?? [ch]));

      const start = performance.now();
      let last = -TICK;
      const step = (now) => {
        const settled = Math.floor(((now - start) / DURATION) * letters.length);
        if (settled >= letters.length) {
          setCopy(null);
          return;
        }
        if (now - last >= TICK) {
          last = now;
          setCopy(letters.map((ch, i) => (i < settled ? ch : twins[i][Math.floor(Math.random() * twins[i].length)])).join(""));
        }
        frame = requestAnimationFrame(step);
      };
      frame = requestAnimationFrame(step);
    });
    return () => {
      stopped = true;
      cancelAnimationFrame(frame);
    };
  }, [text]);

  return (
    // No kerning or ligatures: each letter keeps its own width, in the text and in the copy.
    <h1 ref={ref} className={`${pixel.variable} relative font-pixel [font-kerning:none] [font-variant-ligatures:none] ${className}`}>
      <span className={copy ? "text-transparent" : undefined}>{text}</span>
      {copy && <span aria-hidden="true" className="absolute inset-0">{copy}</span>}
    </h1>
  );
}
