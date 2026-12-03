// One answer of the chat, as Markdown: paragraphs, lists, bold, code and tables, math rendered by
// KaTeX, and the model's citations of the item's sections ("[S3]") as links to that section on
// arXiv, or for an item from elsewhere, to its page. react-markdown builds React elements and
// ignores raw HTML, so an answer can't inject markup. Images are dropped: a paper's text could ask
// the model for an image whose URL leaks data.
"use client";

import katex from "katex";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";

// "[S3]" or "[S2, S5]", as the model cites sections (src/api/chat.py, RULES).
const CITATION = /\[(S\d+(?:\s*,\s*S\d+)*)\]/g;

// Each citation becomes a Markdown link whose address names the section, "[2.1 Setup](#cite-S2)",
// so it survives parsing and the `a` below can draw it. Ids the paper doesn't have are dropped.
function linkCitations(text, titles) {
  return text.replace(CITATION, (_, ids) =>
    ids
      .split(",")
      .map((id) => id.trim())
      .filter((id) => titles[id])
      .map((id) => `[${titles[id].replace(/[[\]\\*_`]/g, "\\$&")}](#cite-${id})`)
      .join(" "),
  );
}

// The answer as plain text, for copying: citations as "(§ 2.1 Setup)".
export function plainAnswer(text, titles) {
  return text.replace(CITATION, (_, ids) => {
    const named = ids.split(",").map((id) => titles[id.trim()]).filter(Boolean);
    return named.length ? `(§ ${named.join("; ")})` : "";
  });
}

// arXiv's HTML pages name sections after their numbers: "2.1 Setup" is #S2.SS1, "Appendix B" #A2,
// "B.1 Data" #A2.SS1 (checked on arxiv.org/html, 11/26). Other headings get no anchor, and the
// link opens the paper's top.
const LEVELS = ["S", "SS", "SSS"];
function arxivAnchor(title) {
  const numbered = title.match(/^(\d+(?:\.\d+){0,2})\.?\s/);
  if (numbered) return numbered[1].split(".").map((n, i) => LEVELS[i] + n).join(".");
  const appendix = title.match(/^(?:Appendix ([A-Z])\b|([A-Z])\.(\d+)\s)/);
  if (!appendix) return null;
  const letter = (appendix[1] ?? appendix[2]).charCodeAt(0) - 64; // A is 1
  return appendix[3] ? `A${letter}.SS${appendix[3]}` : `A${letter}`;
}

// Where a cited section opens: on arXiv, that section of the paper's HTML version
// (arxiv.org/abs/<id> becomes arxiv.org/html/<id>); for an item from elsewhere, its own page.
function sectionHref(item, title) {
  if (item.source !== "arxiv") return item.url;
  const anchor = arxivAnchor(title);
  return `${item.url.replace("/abs/", "/html/")}${anchor ? `#${anchor}` : ""}`;
}

function TeX({ tex, display }) {
  // Bad LaTeX shows as its source in red instead of breaking the answer; trust stays off, so
  // \href and the like can't make links.
  const html = katex.renderToString(tex, { displayMode: display, throwOnError: false });
  return display ? (
    <div className="overflow-x-auto py-1" dangerouslySetInnerHTML={{ __html: html }} />
  ) : (
    <span dangerouslySetInnerHTML={{ __html: html }} />
  );
}

export default function Answer({ text, titles, item }) {
  // How each Markdown element is drawn. Tailwind's reset removes the browser's own spacing and
  // list markers, so they are set here; only the theme's sizes exist (15 px text, 13 px code).
  const components = {
    p: (props) => <p {...clean(props)} />,
    ul: (props) => <ul className="list-disc space-y-1 pl-5" {...clean(props)} />,
    ol: (props) => <ol className="list-decimal space-y-1 pl-5" {...clean(props)} />,
    h1: Heading,
    h2: Heading,
    h3: Heading,
    h4: Heading,
    strong: (props) => <strong className="font-semibold" {...clean(props)} />,
    blockquote: (props) => <blockquote className="border-l-2 border-edge pl-3 text-grey" {...clean(props)} />,
    hr: () => <hr className="border-line" />,
    table: (props) => (
      <div className="overflow-x-auto">
        <table className="text-meta [&_td]:border-t [&_td]:border-line [&_td]:px-2 [&_td]:py-1 [&_th]:px-2 [&_th]:py-1 [&_th]:text-left [&_th]:font-semibold" {...clean(props)} />
      </div>
    ),
    pre: ({ node, children }) =>
      // Display math ($$...$$) arrives as a code block: draw only the math.
      node.children[0]?.properties?.className?.includes("math-display") ? (
        children
      ) : (
        <pre className="overflow-x-auto rounded-md bg-ground p-3 text-meta">{children}</pre>
      ),
    code: ({ node, className = "", children }) => {
      if (className.includes("math-")) {
        return <TeX tex={String(children)} display={className.includes("math-display")} />;
      }
      return <code className="rounded bg-ground px-1 text-meta">{children}</code>;
    },
    a: ({ href = "", children }) => {
      if (href.startsWith("#cite-")) {
        return (
          <a
            href={sectionHref(item, String(children))}
            target="_blank"
            rel="noreferrer"
            className="mx-0.5 inline-block rounded-full border border-edge px-2 align-baseline text-meta text-grey no-underline hover:text-ink"
            aria-label={`Section ${children}, on ${item.source_name} (opens in a new tab)`}
          >
            § {children}
          </a>
        );
      }
      return (
        <a href={href} target="_blank" rel="noreferrer nofollow" className="underline">
          {children}
        </a>
      );
    },
  };
  return (
    <div className="space-y-3 break-words">
      <Markdown
        remarkPlugins={[remarkGfm, remarkMath]}
        components={components}
        disallowedElements={["img"]}
      >
        {linkCitations(text, titles)}
      </Markdown>
    </div>
  );
}

// react-markdown passes the syntax-tree node along with the element's props: the DOM doesn't
// want it.
function clean({ node, ...props }) {
  return props;
}

function Heading(props) {
  return <p className="font-semibold" {...clean(props)} />;
}
