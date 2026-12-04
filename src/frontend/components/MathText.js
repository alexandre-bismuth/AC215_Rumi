// Paper text with its LaTeX math rendered by KaTeX: arXiv titles and abstracts write math as
// $...$, and the app showed it raw. Runs on the server, so KaTeX isn't sent to the browser.
import katex from "katex";

// $$...$$, \(...\) or $...$ (not \$, a literal dollar sign). A $...$ has no space just inside
// either dollar (Pandoc's rule), so prices aren't math: "$5 to $10" stays text. Nor is a $...$
// that starts with a digit and whose closing dollar is followed by one: "$3/$15", "$0.0025-$0.298"
// are prices. (Pandoc's own rule, no digit after any closing dollar, would break "$\pm$3%": on
// 2,601 arXiv abstracts this one changes only the 4 prices among their 1,936 spans.) The capture
// group makes split() return the math at odd positions and the text around it at even ones.
const MATH = /(\$\$[\s\S]+?\$\$|\\\([\s\S]+?\\\)|(?<!\\)\$(?:(?=\d)(?:\\.|[^$\\])+?(?<=\S)\$(?!\d)|(?=[^\s\d])(?:\\.|[^$\\])+?(?<=\S)\$))/;

export default function MathText({ text }) {
  if (!text) return null;
  return text.split(MATH).map((part, i) => {
    // Outside math, LaTeX's text escapes and ranges: "72--76\%" is "72–76%". Only a -- between
    // words or math, so a passage's table rules (|---|) stay as they are.
    if (i % 2 === 0) return part.replace(/\\([%$&_#])/g, "$1").replace(/(?<=\w|^)--(?=\w|$)/g, "–");
    const tex = part.startsWith("$$") || part.startsWith("\\(") ? part.slice(2, -2) : part.slice(1, -1);
    // Inline even for $$: the text sits inside a paragraph. Bad LaTeX shows as its source in red.
    // A bare % would start a LaTeX comment and hide the rest, as in "$32$--$52%$". maxSize: no
    // box (a \rule, a space) over 10 em, so a written text can't cover the page.
    const html = katex.renderToString(tex.replace(/(?<!\\)%/g, "\\%"), { throwOnError: false, maxSize: 10 });
    return <span key={i} dangerouslySetInnerHTML={{ __html: html }} />;
  });
}
