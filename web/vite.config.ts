import { defineConfig } from "vite";

// Absolute base "/" so the build works from nested routes such as /{path}/practice (WB-28); a relative
// base would resolve assets against the route and 404. The server serves dist/ at the origin root.
// Fixed (un-hashed) asset names so a consuming instance can reference dist/assets/index.{js,css}
// stably and not rewrite its host page on every rebuild.
//
// v6 cycle app: a second, separate build (`vite build --mode cycle`) into the same dist/, so the v5
// bundle keeps its exact file set (a shared entry would split tokens.css into an extra chunk that the
// v5 host page does not reference). Cycle output: dist/cycle.html, assets/cycle.{js,css}.
export default defineConfig(({ mode }) => {
  const cycle = mode === "cycle";
  return {
    // v5 묶음은 /study 게이트웨이가 하위 경로에서 쓰므로 예전처럼 상대 경로로 둔다(통합 검토, 2026-11-27)
    base: cycle ? "/" : "./",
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
