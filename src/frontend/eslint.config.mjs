// Lint rules: Next.js's recommended set (React, hooks, accessibility, performance).
// Run with `npm run lint`.
import nextVitals from "eslint-config-next/core-web-vitals";

const eslintConfig = [
  ...nextVitals,
  { ignores: [".next/**", "node_modules/**"] },
];

export default eslintConfig;
