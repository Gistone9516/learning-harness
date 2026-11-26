import { defineConfig } from "vite";

// Relative base so the build works under a local server, a file path, or a tunnel domain.
// Fixed (un-hashed) asset names so a consuming instance can reference dist/assets/index.{js,css}
// stably and not rewrite its host page on every rebuild.
//
// v6 cycle app: a second, separate build (`vite build --mode cycle`) into the same dist/, so the v5
// bundle keeps its exact file set (a shared entry would split tokens.css into an extra chunk that the
// v5 host page does not reference). Cycle output: dist/cycle.html, assets/cycle.{js,css}.
export default defineConfig(({ mode }) => {
  const cycle = mode === "cycle";
  return {
    base: "./",
    build: {
      outDir: "dist",
      target: "es2022",
      emptyOutDir: !cycle,
      rollupOptions: {
        ...(cycle ? { input: { cycle: "cycle.html" } } : {}),
        output: {
          entryFileNames: cycle ? "assets/cycle.js" : "assets/index.js",
          chunkFileNames: cycle ? "assets/cycle-[name].js" : "assets/[name].js",
          assetFileNames: cycle ? "assets/cycle[extname]" : "assets/index[extname]",
        },
      },
    },
  };
});
