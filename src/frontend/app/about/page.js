// URL: /about — the landing page for everyone, signed in or not (at /, only signed-out visitors
// see it), then how Rumi picks papers and who makes it. Public.
import Link from "next/link";
import Landing from "@/components/landing/Landing";
import { Part } from "@/components/legal/Prose";

export const metadata = {
  title: "About",
  description: "How Rumi picks each day's arXiv papers for your research, and who makes it.",
};

export default function AboutPage() {
  return (
    <Landing>
      <div className="mt-16 flex max-w-prose flex-col">
        <Part title="How Rumi picks papers">
          <ul>
            <li>Each day, Rumi fetches the new papers in cs.CL, cs.LG, cs.AI, cs.IR and stat.ML, and splits each one into passages.</li>
            <li>A model (Qwen3-Embedding) turns every passage, and what you told Rumi about your research, into vectors. The papers whose passages come closest come first.</li>
          </ul>
        </Part>
        <Part title="Who makes it">
          <p>
            Students in Harvard’s AC215 course (fall 2026). The code is public on{" "}
            <a href="https://github.com/alexandre-bismuth/AC215_Rumi">GitHub</a>. See also the{" "}
            <Link href="/privacy">privacy</Link> and <Link href="/terms">terms</Link> pages.
          </p>
        </Part>
      </div>
    </Landing>
  );
}
