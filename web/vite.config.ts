/// <reference types="vitest/config" />
import { defineConfig } from "vite";

// Caddy serves dist/ (deploy/Caddyfile): /u/* and /app/* get index.html, /web-assets/* the files.
// No Preact plugin: plain JSX through esbuild keeps the toolchain small.

// The same routing in `npm run dev` / `npm run preview`.
const spaRoutes = (req: { url?: string }, _res: unknown, next: () => void) => {
  if (req.url && /^\/(u|app)(\/|$)/.test(req.url)) req.url = "/web-assets/index.html";
  next();
};

export default defineConfig({
  base: "/web-assets/",
  esbuild: { jsx: "automatic", jsxImportSource: "preact" },
  build: { outDir: "dist", assetsDir: "assets", target: "es2020", sourcemap: false },
  plugins: [
    {
      name: "coachw-spa-routes",
      configureServer: (s) => void s.middlewares.use(spaRoutes),
      configurePreviewServer: (s) => void s.middlewares.use(spaRoutes),
    },
  ],
  // `npm run dev`: forward the API to a local ./scripts/dev.sh
  server: { proxy: { "/v1": "http://127.0.0.1:8000" } },
  test: { environment: "jsdom", testTimeout: 30000, include: ["test/**/*.test.ts", "test/**/*.test.tsx"] },
});
