// Unit tests of lib/ and MathText, run by Playwright in Node: no browser and no app needed.
// The API client's tests call a stand-in for the API and for Google's metadata server.
import { createServer } from "node:http";
import { expect, test } from "@playwright/test";
import MathText from "../components/MathText";
import { apiGet } from "../lib/api";
import { checkItemId, checkPathId, itemHref } from "../lib/ids";
import { fromDay } from "../components/home/format";

test.skip(({ isMobile }) => isMobile, "runs in Node: the desktop run is enough");

test("only a well-formed item id passes: a source, then a plain slug", () => {
  expect(checkItemId("arxiv:2506.05176")).toBe("arxiv:2506.05176");
  expect(checkItemId("arxiv%3A2506.05176")).toBe("arxiv:2506.05176");
  expect(checkItemId("arxiv:2506.05176v2")).toBe("arxiv:2506.05176v2");
  expect(checkItemId("openai:new-embedding_models.v2")).toBe("openai:new-embedding_models.v2");
  expect(checkItemId("openai:_draft-1")).toBe("openai:_draft-1");
  const bad = ["..%2Fprofile", "arxiv:..%2F..%2Fme", "arxiv:2506.05176%2F..", "%E0%A4%A", "", undefined, 42,
    "openai:..", "openai:.hidden", "OpenAI:post", "openai:a b", "openai:a:b", ":post", "openai:", `openai:${"a".repeat(94)}`];
  for (const id of bad) {
    expect(checkItemId(id), String(id)).toBeNull();
  }
});

test("an item's address keeps its colon and encodes the rest", () => {
  expect(itemHref("arxiv:2506.05176")).toBe("/items/arxiv:2506.05176");
  expect(itemHref("openai:new-models")).toBe("/items/openai:new-models");
  expect(itemHref("odd:a/b?c")).toBe("/items/odd:a%2Fb%3Fc");
});

test("other ids in API paths are one plain segment", () => {
  expect(checkPathId(42)).toBe("42");
  expect(checkPathId("reasoning-models")).toBe("reasoning-models");
  for (const bad of [".", "..", "../me", "a/b", "", undefined, null]) {
    expect(checkPathId(bad), String(bad)).toBeNull();
  }
});

test("prices aren't math, math is", () => {
  const math = (text) => MathText({ text }).filter((part) => typeof part !== "string").length;
  expect(math("between $5 and $10 million")).toBe(0);
  expect(math("costs $20,000 or $30,000")).toBe(0);
  expect(math("Evo$^2$ at $\\sim$10 ms, $x$ and $y$")).toBe(4);
  expect(math("Priced at $3/$15 per million tokens, or $0.0025-$0.298 per clip")).toBe(0);
  expect(math("$\\pm$3%, $>$90%, $2^{10}$ and $32$--$52%$")).toBe(5); // a digit after math
  const priced = MathText({ text: "Costs \\$1.50 per hour and runs 2$\\times$ faster" });
  expect(priced[0]).toBe("Costs $1.50 per hour and runs 2"); // \\$ shows as a dollar
  expect(priced.filter((part) => typeof part !== "string")).toHaveLength(1);
});

test("a huge LaTeX box is capped", () => {
  const html = MathText({ text: "$\\rule{300em}{300em}$" })[1].props.dangerouslySetInnerHTML.__html;
  expect(html).not.toContain("width:300em");
  expect(html).toContain("border-right-width:10em");
});

test.describe("the API client on Cloud Run", () => {
  // In this order, and retried together: they share the client's kept token.
  test.describe.configure({ mode: "serial" });

  // The stand-in: GET /computeMetadata/... hands out tokens "<n>" (as JWTs), and every other path
  // answers with `api(token)`: what the API, or Cloud Run in front of it, would.
  const calls = { metadata: 0, api: 0 };
  let minted = 0;
  let api;
  let server;

  test.beforeAll(async () => {
    server = createServer((req, res) => {
      if (req.url.startsWith("/computeMetadata/")) {
        calls.metadata += 1;
        minted += 1;
        const claims = Buffer.from(JSON.stringify({ n: minted, exp: Date.now() / 1000 + 3600 })).toString("base64url");
        setTimeout(() => res.end(`x.${claims}.y`), 50); // slow enough for calls to overlap
        return;
      }
      calls.api += 1;
      const token = req.headers["x-serverless-authorization"]?.split(".")[1];
      const [status, type, body] = api(JSON.parse(Buffer.from(token, "base64url").toString()).n);
      res.writeHead(status, { "Content-Type": type }).end(body);
    });
    await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
    const host = `127.0.0.1:${server.address().port}`;
    Object.assign(process.env, { API_AUTH: "google", API_URL: `http://${host}`, GCE_METADATA_HOST: host });
  });

  test.afterAll(() => {
    server.close();
    for (const name of ["API_AUTH", "API_URL", "GCE_METADATA_HOST"]) delete process.env[name];
  });

  test.beforeEach(() => Object.assign(calls, { metadata: 0, api: 0 }));

  const ok = [200, "application/json", "{}"];
  const cloudRunRefuses = [401, "text/html", "<html>401 Unauthorized</html>"];

  test("calls made together share one token", async () => {
    api = () => ok;
    const answers = await Promise.all([1, 2, 3].map(() => apiGet("/digest", { token: "user" })));
    expect(answers.map((answer) => answer.status)).toEqual([200, 200, 200]);
    expect(calls).toEqual({ metadata: 1, api: 3 });
  });

  test("a token Cloud Run refuses is fetched again, and the call made once more", async () => {
    let refused = null;
    api = (n) => {
      refused ??= n; // the token the client holds now, as if it had expired early
      return n === refused ? cloudRunRefuses : ok;
    };
    expect((await apiGet("/digest", { token: "user" })).status).toBe(200);
    expect(calls).toEqual({ metadata: 1, api: 2 });
  });

  test("the API's own 401, the user's sign-in, isn't tried again", async () => {
    api = () => [401, "application/json", '{"detail": "Sign in"}'];
    expect((await apiGet("/digest", { token: "user" })).status).toBe(401);
    expect(calls).toEqual({ metadata: 0, api: 1 });
  });

  test("a second refusal counts as the API down, not as a sign-in to renew", async () => {
    api = () => cloudRunRefuses;
    expect(await apiGet("/digest", { token: "user" })).toEqual({ status: 0, data: null });
    expect(calls).toEqual({ metadata: 1, api: 2 });
  });
});

test("an older front page pick says which day it is from; today's and newer ones don't", () => {
  expect(fromDay({ day: "2026-11-20" }, "2026-11-23")).toBe("From Friday 20 November. ");
  expect(fromDay({ day: "2026-11-23" }, "2026-11-23")).toBe("");
  expect(fromDay({ day: "2026-11-24" }, "2026-11-23")).toBe(""); // a weekend's announcement
  expect(fromDay({ day: null }, "2026-11-23")).toBe(""); // an example paper
});
