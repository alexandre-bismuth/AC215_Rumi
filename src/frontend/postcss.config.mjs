// PostCSS settings, from Tailwind's Next.js guide. Next.js passes every CSS file through PostCSS;
// Tailwind's plugin turns app/globals.css (@import "tailwindcss", @theme) into plain CSS.
// It runs at build time only: the browser gets the generated CSS.
const config = {
  plugins: {
    "@tailwindcss/postcss": {},
  },
};

export default config;
