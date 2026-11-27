// URL: /terms — the rules for using Rumi, short and plain. Public.
import Link from "next/link";
import Prose, { Part } from "@/components/legal/Prose";

export const metadata = {
  title: "Terms",
  description: "The rules for using Rumi, a free student project.",
};

export default function TermsPage() {
  return (
    <Prose title="Terms" lead="By using Rumi you agree to these terms. Last updated 26 November 2026.">
      <Part title="What Rumi is">
        <p>
          Rumi is a free student project, made in Harvard’s AC215 course. It comes as it is,
          without any guarantee: it may be down, make mistakes, change, or stop.
        </p>
      </Part>

      <Part title="Papers and generated text">
        <ul>
          <li>Papers come from arXiv. Each belongs to its authors, under its own licence; Rumi shows their public details and links to arXiv.</li>
          <li>Headlines, summaries, reasons and chat answers are written by a model and can be wrong. Check the paper before you rely on them.</li>
        </ul>
      </Part>

      <Part title="Your account and what you add">
        <ul>
          <li>You sign in with your own Google or GitHub account, and you are responsible for what is done with it.</li>
          <li>What you add (your description, sources, questions) stays yours. You let Rumi use it to run the service for you, as the <Link href="/privacy">privacy page</Link> describes.</li>
          <li>Only add material you have the right to share.</li>
        </ul>
      </Part>

      <Part title="Fair use">
        <p>
          Don’t try to reach other people’s data, overload or copy the service in bulk, or get around
          its limits, such as the daily number of chat questions. Rumi may close an account that does.
        </p>
      </Part>

      <Part title="Leaving">
        <p>You can delete your data at any time, in your <Link href="/account">account</Link>.</p>
      </Part>

      <Part title="Changes">
        <p>If these terms change, this page shows the new version and its date.</p>
      </Part>
    </Prose>
  );
}
