// Next.js settings.
// "standalone" makes `next build` produce a small self-contained server
// (.next/standalone/server.js) that the Docker image runs without node_modules.
const nextConfig = {
  output: "standalone",
  // Security headers on every page:
  // - nosniff: a file is only ever read as the type the server says it is;
  // - the referrer: other sites see only "https://<this site>". Firebase needs that much: the web
  //   key only works from this site's address (ADR 0045);
  // - no other site may show these pages in a frame (clickjacking), no plugins, and no <base> tag
  //   pointing links elsewhere.
  // No policy for scripts: Firebase's sign-in pop-up and Next.js's own inline scripts would need
  // one written and tested around them.
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'" },
        ],
      },
    ];
  },
};

export default nextConfig;
