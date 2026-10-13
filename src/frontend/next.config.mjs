// Next.js settings.
// "standalone" makes `next build` produce a small self-contained server
// (.next/standalone/server.js) that the Docker image runs without node_modules.
const nextConfig = {
  output: "standalone",
};

export default nextConfig;
