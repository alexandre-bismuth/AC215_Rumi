// A headline in a pixel font (Geist Pixel): the landing page's, and the front page's while a
// digest is built (components/home/DigestLoading.js). Its letters flicker through other letters,
// then settle:
// - once as the page opens, left to right;
// - under the pointer: the letters under it and their neighbours flicker for as long as it stays,
//   and settle again, one by one, once it moves away.
// The real text is always in the page (screen readers, search engines, no JavaScript); the
// flicker is a copy laid over it. A letter only ever flickers through letters as wide as itself,
// so the copy wraps exactly like the text and nothing moves. Off for people who ask their system
// for less motion. "use client": the flicker runs in the browser.
"use client";

import { Geist_Pixel } from "next/font/google";
import { useEffect, useRef, useState } from "react";

// Loaded here, not in the layout, so only the pages that can show it (/ and /about) preload it
// (17 kB). block: until it arrives, the headline waits rather than showing another font
// first; so no fallback font is sized to match it.
const pixel = Geist_Pixel({
  weight: "400",
  subsets: ["latin"],
  display: "block",
  adjustFontFallback: false,
  variable: "--font-geist-pixel",
});

const GLYPHS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789#%&*+=<>/?";
const DURATION = 900; // ms, from the first letter settling to the last, as the page opens
const TICK = 60; // ms between flickers
const REACH = 2; // letters on each side of the pointer that flicker with the one under it
const SETTLE = [150, 550]; // ms: a letter the pointer left settles at a random time in this range

// The letter under a point, from the text node there (the text or its copy: same letters, same
// places), or -1 when the point is on no letter (past the end of a line, between lines).
function letterAt(x, y) {
  const pos = document.caretPositionFromPoint?.(x, y);
  const range = pos ? null : document.caretRangeFromPoint?.(x, y);
  const node = pos ? pos.offsetNode : range?.startContainer;
  const offset = pos ? pos.offset : range?.startOffset;
  if (node?.nodeType !== Node.TEXT_NODE) return -1;
  // The caret is between two letters: the one under the point is on either side.
  for (const i of [offset, offset - 1]) {
    if (i < 0 || i >= node.length) continue;
    const letter = document.createRange();
    letter.setStart(node, i);
    letter.setEnd(node, i + 1);
    const box = letter.getBoundingClientRect();
    if (x >= box.left - 4 && x <= box.right + 4 && y >= box.top && y <= box.bottom) return i;
  }
  return -1;
}

// as: the element, "h1" unless the page already has its title.
export default function PixelHeadline({ text, as: Tag = "h1", className = "" }) {
  const ref = useRef(null);
  const [copy, setCopy] = useState(null); // the flickering copy, or null once all settled
  const hover = useRef(null); // the pointer's letter while it is on the headline: (pointer) => void

  useEffect(() => {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let frame = 0;
    let stopped = false;
    const letters = [...text];
    // When each letter settles (ms, performance.now()); Infinity while the pointer is on it.
    const until = letters.map(() => 0);
    let twins = null;
    let last = -TICK;

    const step = (now) => {
      frame = 0;
      if (!until.some((t) => t > now)) {
        setCopy(null);
        return;
      }
      if (now - last >= TICK) {
        last = now;
        setCopy(letters.map((ch, i) => (until[i] > now ? twins[i][Math.floor(Math.random() * twins[i].length)] : ch)).join(""));
      }
      frame = requestAnimationFrame(step);
    };
    const run = () => {
      if (!frame && !stopped) frame = requestAnimationFrame(step);
    };

    // The pointer's letter, or -1 when it left: its neighbourhood flickers until it moves on.
    let center = -1;
    hover.current = (index) => {
      if (!twins || index === center) return;
      const now = performance.now();
      letters.forEach((ch, i) => {
        const near = index >= 0 && Math.abs(i - index) <= REACH;
        if (near) until[i] = Infinity;
        else if (until[i] === Infinity) until[i] = now + SETTLE[0] + Math.random() * (SETTLE[1] - SETTLE[0]);
      });
      center = index;
      run();
    };

    document.fonts.ready.then(() => {
      if (stopped || !ref.current) return;
      // Each glyph's width in the font as drawn, so a letter is swapped only for its twins.
      const style = getComputedStyle(ref.current);
      const ctx = document.createElement("canvas").getContext("2d");
      ctx.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
      const width = (ch) => ctx.measureText(ch).width.toFixed(2);
      const byWidth = new Map();
      for (const ch of GLYPHS) byWidth.set(width(ch), [...(byWidth.get(width(ch)) ?? []), ch]);
      twins = letters.map((ch) => (ch === " " ? [ch] : byWidth.get(width(ch)) ?? [ch]));
      // The opening: letters settle one after another, left to right.
      const start = performance.now();
      letters.forEach((_, i) => {
        until[i] = start + (DURATION * (i + 1)) / letters.length;
      });
      run();
    });
    return () => {
      stopped = true;
      hover.current = null;
      cancelAnimationFrame(frame);
    };
  }, [text]);

  return (
    // No kerning or ligatures: each letter keeps its own width, in the text and in the copy.
    <Tag
      ref={ref}
      onPointerMove={(e) => hover.current?.(letterAt(e.clientX, e.clientY))}
      onPointerLeave={() => hover.current?.(-1)}
      className={`${pixel.variable} relative font-pixel [font-kerning:none] [font-variant-ligatures:none] ${className}`}
    >
      <span className={copy ? "text-transparent" : undefined}>{text}</span>
      {copy && <span aria-hidden="true" className="absolute inset-0">{copy}</span>}
    </Tag>
  );
}
