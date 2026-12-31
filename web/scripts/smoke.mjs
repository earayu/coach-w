// Headless browser smoke test of the built site (run `npm run build` first).
// Serves dist/ the way deploy/Caddyfile does (/u/*, /app/* → index.html; /web-assets/* → files)
// with a fake API answering a synthetic 112-run dashboard, then checks, on a 390×844 phone and a
// 1280×800 desktop: no console error, no uncaught exception, no horizontal overflow, the empty /
// 404 / no-credential states, the fragment credentials being cleared, and that both posters
// export a valid PNG. Screenshots go to artifacts/ (not committed).

import { createServer } from "node:http";
import { readFile, mkdir, writeFile } from "node:fs/promises";
import { extname, join, normalize, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { dashboardOf, makeRuns } from "./fixture.mjs";

const root = resolve(fileURLToPath(new URL("..", import.meta.url)));
const dist = join(root, "dist");
const out = join(root, "artifacts");
const INVITE = "smoke-invite-code";
const ATHLETE = "3f2b8c1e-9a4d-4e7f-b6a1-0c5d2e8f9a7b";
const runs = makeRuns(112);
const leaks = [];

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png" };

function json(res, status, body) {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(body));
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.search.includes(INVITE) || url.search.includes(ATHLETE)) leaks.push(req.url);
  const year = url.searchParams.get("year") === "all" || !url.searchParams.get("year") ? "all" : Number(url.searchParams.get("year"));
  if (url.pathname === "/v1/u/demo/dashboard") return json(res, 200, dashboardOf(runs, year));
  if (url.pathname === "/v1/u/empty/dashboard") return json(res, 200, dashboardOf([], year, { handle: "empty", display_name: "" }));
  if (url.pathname.startsWith("/v1/u/")) return json(res, 404, { detail: "Not Found" });
  if (url.pathname === "/v1/me/dashboard") {
    if (req.headers["x-invite-code"] !== INVITE || req.headers["x-athlete-id"] !== ATHLETE) return json(res, 401, { detail: "no" });
    return json(res, 200, dashboardOf(runs, year, { handle: "demo", display_name: "" }));
  }
  let file = null;
  if (/^\/(u|app)(\/|$)/.test(url.pathname)) file = join(dist, "index.html");
  else if (url.pathname.startsWith("/web-assets/")) {
    file = normalize(join(dist, url.pathname.slice("/web-assets/".length)));
    if (!file.startsWith(dist)) file = null;
  }
  if (!file) return json(res, 404, { detail: "not here (LiveKit in production)" });
  try {
    const body = await readFile(file);
    res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" });
    res.end(body);
  } catch {
    json(res, 404, { detail: "missing" });
  }
});

await new Promise((r) => server.listen(0, "127.0.0.1", r));
const base = `http://127.0.0.1:${server.address().port}`;
await mkdir(out, { recursive: true });

const VIEWPORTS = [
  { name: "mobile", viewport: { width: 390, height: 844 }, deviceScaleFactor: 3, isMobile: true, hasTouch: true },
  { name: "desktop", viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1, isMobile: false, hasTouch: false },
];

const failures = [];
const results = [];
const fail = (msg) => failures.push(msg);

async function pngInfo(page) {
  await page.waitForSelector("[data-testid=poster-img]", { timeout: 15000 });
  return page.evaluate(async () => {
    const img = document.querySelector("[data-testid=poster-img]");
    const buf = new Uint8Array(await (await fetch(img.src)).arrayBuffer());
    const sig = [137, 80, 78, 71, 13, 10, 26, 10].every((b, i) => buf[i] === b);
    const view = new DataView(buf.buffer);
    return { bytes: buf.length, sig, width: view.getUint32(16), height: view.getUint32(20) };
  });
}

async function savePoster(page, name) {
  const b64 = await page.evaluate(async () => {
    const img = document.querySelector("[data-testid=poster-img]");
    const buf = new Uint8Array(await (await fetch(img.src)).arrayBuffer());
    let s = "";
    for (const x of buf) s += String.fromCharCode(x);
    return btoa(s);
  });
  await writeFile(join(out, name), Buffer.from(b64, "base64"));
}

function checkPng(label, info) {
  if (!info.sig || info.bytes < 20000 || info.width !== 1080 || info.height !== 1920) fail(`${label}: bad PNG ${JSON.stringify(info)}`);
}

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

const browser = await chromium.launch();
try {
  for (const vp of VIEWPORTS) {
    const context = await browser.newContext({ ...vp, name: undefined });
    const page = await context.newPage();
    const errors = [];
    page.on("console", (m) => m.type() === "error" && errors.push(`console: ${m.text()}`));
    page.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
    const step = async (label, fn) => {
      const before = errors.length;
      try {
        await fn();
      } catch (e) {
        fail(`${vp.name} ${label}: ${e.message.split("\n")[0]}`);
      }
      const ov = await overflow(page).catch(() => 0);
      if (ov > 0) fail(`${vp.name} ${label}: horizontal overflow ${ov}px`);
      for (const e of errors.slice(before)) fail(`${vp.name} ${label}: ${e}`);
      results.push({ viewport: vp.name, step: label, overflow: ov });
    };

    await step("public page", async () => {
      await page.goto(`${base}/u/demo`);
      await page.waitForSelector(".hero .num");
      await page.waitForTimeout(300);
      await page.screenshot({ path: join(out, `${vp.name}-public.png`), fullPage: true });
      await page.screenshot({ path: join(out, `${vp.name}-public-first-screen.png`) });
    });

    await step("year switch", async () => {
      await page.getByRole("button", { name: "2025", exact: true }).click();
      await page.waitForFunction(() => new URL(location.href).searchParams.get("year") === "2025");
      await page.waitForSelector(".page:not(.is-loading)");
    });

    await step("pick a run on the list", async () => {
      await page.locator(".run").first().click();
      await page.waitForSelector(".detail");
      await page.waitForTimeout(400);
      await page.locator(".map-card").screenshot({ path: join(out, `${vp.name}-map-selected.png`) });
    });

    await step("tap the map", async () => {
      const box = await page.locator(".map-canvas").boundingBox();
      if (vp.hasTouch) await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
      else await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.wheel(0, -200).catch(() => {});
    });

    await step("run poster", async () => {
      await page.locator(".thumb").first().click();
      const info = await pngInfo(page);
      checkPng(`${vp.name} run poster`, info);
      results.push({ viewport: vp.name, poster: "run", ...info });
      await page.screenshot({ path: join(out, `${vp.name}-poster-run-modal.png`) });
      await savePoster(page, `poster-run-${vp.name}.png`);
      await page.getByRole("button", { name: "关闭" }).click();
    });

    await step("year poster", async () => {
      await page.getByRole("button", { name: /分享海报/ }).click();
      const info = await pngInfo(page);
      checkPng(`${vp.name} year poster`, info);
      results.push({ viewport: vp.name, poster: "year", ...info });
      await savePoster(page, `poster-year-${vp.name}.png`);
      await page.keyboard.press("Escape");
    });

    await step("all-time poster", async () => {
      await page.getByRole("button", { name: "全部", exact: true }).click();
      await page.waitForSelector(".page:not(.is-loading)");
      await page.getByRole("button", { name: /分享海报/ }).click();
      checkPng(`${vp.name} all-time poster`, await pngInfo(page));
      await savePoster(page, `poster-all-${vp.name}.png`);
      await page.keyboard.press("Escape");
    });

    await step("indoor filter", async () => {
      await page.getByRole("tab", { name: /室内/ }).click();
      await page.locator(".run").first().click();
      await page.waitForSelector(".detail");
    });

    await step("app page with fragment credentials", async () => {
      await page.goto(`${base}/app/dashboard#invite=${INVITE}&athlete=${ATHLETE}`);
      await page.waitForSelector(".hero .num");
      const hash = await page.evaluate(() => location.hash);
      if (hash) fail(`${vp.name}: credentials left in the URL fragment (${hash})`);
      await page.reload();
      await page.waitForSelector(".hero .num");
      await page.screenshot({ path: join(out, `${vp.name}-app.png`) });
    });

    await step("app page with injected credentials", async () => {
      const p2 = await context.newPage();
      p2.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      p2.on("console", (m) => m.type() === "error" && errors.push(`console: ${m.text()}`));
      await p2.addInitScript(([i, a]) => (window.__COACHW_AUTH__ = { inviteCode: i, athleteId: a }), [INVITE, ATHLETE]);
      await p2.goto(`${base}/app/dashboard`);
      await p2.waitForSelector(".hero .num");
      await p2.close();
    });

    await step("app share bridge gets the poster PNG", async () => {
      const p4 = await context.newPage();
      p4.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      p4.on("console", (m) => m.type() === "error" && errors.push(`console: ${m.text()}`));
      await p4.addInitScript(([i, a]) => {
        window.__COACHW_AUTH__ = { inviteCode: i, athleteId: a };
        window.__shared = [];
        window.webkit = { messageHandlers: { coachwShare: { postMessage: (m) => window.__shared.push(m) } } };
      }, [INVITE, ATHLETE]);
      await p4.goto(`${base}/app/dashboard`);
      await p4.waitForSelector(".hero .num");
      await p4.getByRole("button", { name: /分享海报/ }).click();
      await p4.waitForSelector("[data-testid=poster-img]", { timeout: 15000 });
      await p4.getByRole("button", { name: "保存 / 分享图片" }).click();
      await p4.waitForFunction(() => window.__shared.length === 1);
      const msg = await p4.evaluate(() => {
        const m = window.__shared[0];
        return { type: m.type, filename: m.filename, prefix: m.dataUrl.slice(0, 22), bytes: atob(m.dataUrl.split(",")[1]).length };
      });
      if (msg.type !== "png" || msg.prefix !== "data:image/png;base64," || !/^coachw-.*\.png$/.test(msg.filename) || msg.bytes < 20000) {
        fail(`${vp.name}: bad coachwShare message ${JSON.stringify(msg)}`);
      }
      results.push({ viewport: vp.name, bridge: msg });
      await p4.close();
    });

    await step("app page without credentials", async () => {
      const p3 = await browser.newPage({ viewport: vp.viewport });
      p3.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      await p3.goto(`${base}/app/dashboard`);
      await p3.getByText("请在 Coach W App 内打开").waitFor();
      await p3.screenshot({ path: join(out, `${vp.name}-app-no-credentials.png`) });
      await p3.close();
    });

    await step("404 page", async () => {
      // the API answers 404, which the browser logs as a failed resource: expected here
      const before = errors.length;
      await page.goto(`${base}/u/nobody-here`);
      await page.getByText("该跑步主页未公开或不存在").waitFor();
      errors.splice(before, errors.length - before, ...errors.slice(before).filter((e) => !e.includes("404")));
      await page.screenshot({ path: join(out, `${vp.name}-404.png`) });
    });

    await step("empty dashboard", async () => {
      await page.goto(`${base}/u/empty`);
      await page.getByText("还没有跑步记录").waitFor();
    });

    await context.close();
  }
} finally {
  await browser.close();
  server.close();
}

if (leaks.length) fail(`credentials in a query string: ${leaks.join(", ")}`);
await writeFile(join(out, "smoke.json"), JSON.stringify({ results, failures }, null, 2));
for (const r of results) if (r.poster) console.log(`  ${r.viewport} ${r.poster} poster: ${r.width}×${r.height}, ${r.bytes} bytes`);
if (failures.length) {
  console.error(`smoke: ${failures.length} failure(s)`);
  for (const f of failures) console.error(`  - ${f}`);
  process.exit(1);
}
console.log(`smoke: ok (${results.filter((r) => r.step).length} steps on 390×844 and 1280×800, 0 console errors, 0 overflow)`);
