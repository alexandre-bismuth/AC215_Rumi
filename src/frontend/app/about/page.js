// URL: /about — what Rumi is, how it picks papers, and who makes it. Public.
import Link from "next/link";
import Prose, { Part } from "@/components/legal/Prose";

export const metadata = {
  title: "About",
  description: "How Rumi picks each day's arXiv papers for your research, and who makes it.",
};

export default function AboutPage() {
  return (
    <Prose title="About Rumi" lead="Today’s arXiv papers, picked for your research.">
      <Part title="What it does">
        <p>
          Hundreds of papers reach arXiv every day in machine learning and language alone. You tell
          Rumi what you work on, and each morning it gives you a front page: the few new papers
          closest to your work, each with why it’s there. You can ask about any paper and save the
          ones you want to keep. A weekly email is coming soon.
        </p>
      </Part>

      <Part title="How it picks papers">
        <ul>
          <li>Each day, Rumi fetches the new papers in cs.CL, cs.LG, cs.AI, cs.IR and stat.ML, and splits each one into passages.</li>
          <li>A model (Qwen3-Embedding) turns every passage, and what you told Rumi about your research, into vectors. The papers whose passages come closest come first.</li>
        </ul>
      </Part>

      <Part title="Who makes it">
        <p>
          Students in Harvard’s AC215 course (fall 2026). The code is public on{" "}
          <a href="https://github.com/alexandre-bismuth/AC215_Rumi">GitHub</a>. See also{" "}
          <Link href="/privacy">privacy</Link> and <Link href="/terms">terms</Link>.
        </p>
      </Part>
    </Prose>
  );
}
