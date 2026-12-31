# web

The running pages (`docs/spec.md` 11.3): a public page `/u/{handle}` and the page the iOS app
opens in a WebView, `/app/dashboard`; plus the static App Store pages `/privacy`, `/terms`,
`/support` and the landing page `/download` (COCH-42, COCH-49). Preact + Vite, built to static files that Caddy serves
(`web/Dockerfile`, `deploy/Caddyfile`); no Node process runs on the server.

```sh
npm ci
npm run dev        # http://localhost:5173/u/<handle>, /v1 proxied to a local ./scripts/dev.sh
npm run check      # lint + typecheck + unit tests + production build
npm run smoke      # after a build: headless Chromium on 390×844 and 1280×800 against a synthetic
                   # 112-run dashboard (needs `npx playwright install chromium` once)
```

| Path | What |
|---|---|
| `src/App.tsx`, `src/route.ts` | which page a URL is |
| `src/lib/site.ts` | site URL, support email, TestFlight / App Store links, page language |
| `src/components/DocShell.tsx` | frame of the static pages: brand, 中文 / English switch, links between them |
| `src/components/{Privacy,Terms,Support,Download}Page.tsx` | the static pages; `GrowthCard` (in `DownloadPage.tsx`) sits at the bottom of `/u/{handle}` only |
| `src/lib/auth.ts` | `/app/dashboard` credentials: injected `window.__COACHW_AUTH__`, or `#invite=…&athlete=…` (cleared at once), kept in `sessionStorage`; never in a query string |
| `src/lib/api.ts` | the two dashboard endpoints |
| `src/lib/polyline.ts`, `geo.ts`, `draw.ts` | decode `summary_polyline`, project, draw glowing routes on a canvas (no map tiles) |
| `src/lib/poster.ts` | share posters (1080×1920 PNG), drawn from numbers and routes only |
| `src/lib/story.ts` | warm Chinese copy from the real numbers: headline, highlights, poster quotes, run badges |
| `src/lib/dashCache.ts` | in-app instant open: per-year localStorage copies (stale-while-revalidate) and `window.__COACHW_BOOT_DATA__` |
| `src/lib/appShell.ts` | in-app native feel: no page zoom, no selection or callouts |
| `src/lib/autoPoster.ts` | the poster gallery's cards and the idle-time paint queue / cache (no "generate" button) |
| `src/components/` | story banner, KPI cards, poster gallery, route map, heatmap, route cards, run list |
| `scripts/fixture.mjs` | synthetic dashboard for tests and the smoke run (made-up routes) |

Visual inspiration: running_page (MIT), see `THIRD_PARTY_NOTICES.md`.
