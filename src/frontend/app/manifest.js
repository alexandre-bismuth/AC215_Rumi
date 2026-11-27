// /manifest.webmanifest: what a phone shows when Rumi is added to its home screen.
export default function manifest() {
  return {
    name: "Rumi",
    short_name: "Rumi",
    description: "Today’s hottest signals, without the clutter, picked for you.",
    start_url: "/",
    display: "standalone",
    background_color: "#0F1216",
    theme_color: "#0F1216",
    icons: [
      { src: "/icon.png", sizes: "512x512", type: "image/png" },
      { src: "/apple-icon.png", sizes: "180x180", type: "image/png" },
    ],
  };
}
