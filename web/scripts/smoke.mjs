// Headless browser smoke test of the built site (run `npm run build` first).
// Serves dist/ the way deploy/Caddyfile does (/u/*, /app/* → index.html; /web-assets/* → files)
// with a fake API answering a synthetic 112-run dashboard, then checks, on a 390×844 phone and a
// 1280×800 desktop: no console error, no uncaught exception, no horizontal overflow, no overlapping
// text in the story / poster / KPI blocks, the empty / 404 / no-credential states, the fragment
// credentials being cleared, and that the poster gallery is already painted — three valid
// 1080×1920 PNGs on the page without touching any "generate" button (COCH-34) — and repaints on a
// year switch or a picked run; the App Store pages /terms, /support, /download (COCH-49) and the
// growth card at the bottom of /u/{handle} (absent from /app/dashboard). Screenshots go to artifacts/ (not committed).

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
// a JWT-shaped access token for the Bearer check (the page reads only `sub`, never verifies it)
const TOKEN = `${Buffer.from('{"alg":"HS256"}').toString("base64url")}.${Buffer.from('{"sub":"smoke-user"}').toString("base64url")}.c2ln`;
const runs = makeRuns(112);
const leaks = [];

// the exact pages deploy/Caddyfile sends to index.html besides /u/* and /app/*
const STATIC_PAGES = ["/privacy", "/terms", "/support", "/download"];
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png" };

function json(res, status, body) {
  res.writeHead(status, { "content-type": "application/json" });
  res.end(JSON.stringify(body));
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, "http://x");
  if (url.search.includes(INVITE) || url.search.includes(ATHLETE) || req.url.includes(TOKEN)) leaks.push(req.url);
  const year = url.searchParams.get("year") === "all" || !url.searchParams.get("year") ? "all" : Number(url.searchParams.get("year"));
  if (url.pathname === "/v1/u/demo/dashboard") return json(res, 200, dashboardOf(runs, year));
  if (url.pathname === "/v1/u/empty/dashboard") return json(res, 200, dashboardOf([], year, { handle: "empty", display_name: "" }));
  if (url.pathname.startsWith("/v1/u/")) return json(res, 404, { detail: "Not Found" });
  if (url.pathname === "/v1/me/dashboard") {
    const bearer = req.headers.authorization === `Bearer ${TOKEN}`;
    if (!bearer && (req.headers["x-invite-code"] !== INVITE || req.headers["x-athlete-id"] !== ATHLETE)) return json(res, 401, { detail: "no" });
    return json(res, 200, dashboardOf(runs, year, { handle: "demo", display_name: "" }));
  }
  let file = null;
  if (/^\/(u|app)(\/|$)/.test(url.pathname) || STATIC_PAGES.includes(url.pathname)) file = join(dist, "index.html");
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

const posterImg = (kind) => `[data-testid=auto-poster][data-kind=${kind}] img[data-testid=poster-img]`;

/** Wait (without clicking anything) until the gallery shows all its painted posters. */
async function waitGallery(page, count = 3) {
  await page.waitForFunction((n) => document.querySelectorAll("[data-testid=auto-poster] img[data-testid=poster-img]").length >= n, count, { timeout: 20000 });
}

async function pngInfo(page, selector) {
  await page.waitForSelector(selector, { timeout: 20000 });
  return page.evaluate(async (sel) => {
    const img = document.querySelector(sel);
    const buf = new Uint8Array(await (await fetch(img.src)).arrayBuffer());
    const sig = [137, 80, 78, 71, 13, 10, 26, 10].every((b, i) => buf[i] === b);
    const view = new DataView(buf.buffer);
    return { bytes: buf.length, sig, width: view.getUint32(16), height: view.getUint32(20) };
  }, selector);
}

/** Pairs of text runs whose boxes overlap, and text sticking out of the viewport. */
async function textProblems(page, selector) {
  return page.evaluate((sel) => {
    const boxes = [];
    for (const rootEl of document.querySelectorAll(sel)) {
      const walker = document.createTreeWalker(rootEl, NodeFilter.SHOW_TEXT);
      for (let n = walker.nextNode(); n; n = walker.nextNode()) {
        if (!n.textContent.trim()) continue;
        const range = document.createRange();
        range.selectNodeContents(n);
        // glyph boxes are taller than a tight line box (line-height 1.05 on big numbers): use the line box
        const lh = parseFloat(getComputedStyle(n.parentElement).lineHeight);
        // text in a horizontal strip (the poster gallery) may scroll out of view on purpose
        const clipped = !!n.parentElement.closest(".gallery");
        for (const g of range.getClientRects()) {
          if (!(g.width > 0 && g.height > 0)) continue;
          const inset = Number.isFinite(lh) && g.height > lh ? (g.height - lh) / 2 : 0;
          const r = { left: g.left, right: g.right, top: g.top + inset, bottom: g.bottom - inset };
          boxes.push({ t: n.textContent.trim().slice(0, 24), r, clipped });
        }
      }
    }
    const out = [];
    for (const b of boxes) if (!b.clipped && (b.r.right > window.innerWidth + 1 || b.r.left < -1)) out.push(`"${b.t}" outside the viewport`);
    for (let i = 0; i < boxes.length; i++) {
      for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i].r;
        const b = boxes[j].r;
        const w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
        const h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
        if (w > 1 && h > 1) out.push(`"${boxes[i].t}" overlaps "${boxes[j].t}"`);
      }
    }
    return out;
  }, selector);
}

async function savePoster(page, selector, name) {
  const b64 = await page.evaluate(async (sel) => {
    const img = document.querySelector(sel);
    const buf = new Uint8Array(await (await fetch(img.src)).arrayBuffer());
    let s = "";
    for (const x of buf) s += String.fromCharCode(x);
    return btoa(s);
  }, selector);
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

    const checkText = async (label) => {
      for (const p of await textProblems(page, ".story, .gallery-card, .kpis")) fail(`${vp.name} ${label}: ${p}`);
    };
    const checkPosters = async (label, kinds = ["year", "run", "peak"]) => {
      for (const kind of kinds) {
        const info = await pngInfo(page, posterImg(kind));
        checkPng(`${vp.name} ${label} ${kind} poster`, info);
        results.push({ viewport: vp.name, poster: `${label}/${kind}`, ...info });
      }
    };
    const srcOf = (kind) => page.locator(posterImg(kind)).getAttribute("src");

    await step("public page paints the posters with no click", async () => {
      await page.goto(`${base}/u/demo`);
      await page.waitForSelector(".hero .num");
      await page.screenshot({ path: join(out, `${vp.name}-public-first-screen.png`) });
      await waitGallery(page);
      if (await page.getByRole("button", { name: /生成/ }).count()) fail(`${vp.name}: a "generate" button is still on the page`);
      const story = await page.locator(".story-headline").textContent();
      if (!/个全马|全程马拉松|千公里|重塑自己/.test(story ?? "")) fail(`${vp.name}: no distance story (${story})`);
      if ((await page.locator(".badges .badge").count()) < 2) fail(`${vp.name}: fewer than two highlight capsules`);
      await checkPosters("all");
      for (const kind of ["year", "run", "peak"]) await savePoster(page, posterImg(kind), `poster-auto-${kind}-${vp.name}.png`);
      await checkText("public page");
      await page.locator(".gallery-card").screenshot({ path: join(out, `${vp.name}-gallery.png`) });
      await page.screenshot({ path: join(out, `${vp.name}-public.png`), fullPage: true });
    });

    if (vp.isMobile) {
      await step("swipe the gallery", async () => {
        await page.locator(".gallery").evaluate((el) => el.scrollTo({ left: el.scrollWidth }));
        await page.waitForFunction(() => document.querySelectorAll(".dot")[2]?.classList.contains("on"));
        await page.locator(".gallery-card").screenshot({ path: join(out, `${vp.name}-gallery-swiped.png`) });
      });
    }

    await step("year switch repaints the year poster", async () => {
      const before = await srcOf("year");
      await page.getByRole("button", { name: "2025", exact: true }).click();
      await page.waitForFunction(() => new URL(location.href).searchParams.get("year") === "2025");
      await page.waitForSelector(".page:not(.is-loading)");
      await page.waitForSelector(`${posterImg("year")}[alt^="2025"]`, { timeout: 20000 });
      if ((await srcOf("year")) === before) fail(`${vp.name}: year poster not repainted after the switch`);
      await waitGallery(page);
      await checkPosters("2025");
      await savePoster(page, posterImg("year"), `poster-year-${vp.name}.png`);
      await checkText("year 2025");
    });

    await step("pick a run on the list", async () => {
      await page.locator(".run").first().click();
      await page.waitForSelector(".detail");
      await page.waitForSelector(`[data-testid=auto-poster][data-kind=run] figcaption:text("选中的这一次")`);
      await page.waitForSelector(posterImg("run"), { timeout: 20000 });
      await page.waitForTimeout(400);
      await page.locator(".map-card").screenshot({ path: join(out, `${vp.name}-map-selected.png`) });
    });

    await step("tap the map", async () => {
      const box = await page.locator(".map-canvas").boundingBox();
      if (vp.hasTouch) await page.touchscreen.tap(box.x + box.width / 2, box.y + box.height / 2);
      else await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
      await page.mouse.wheel(0, -200).catch(() => {});
    });

    await step("route card swaps in its run poster", async () => {
      const thumb = page.locator(".thumb").nth(1);
      await thumb.click();
      await page.waitForSelector(`[data-testid=auto-poster][data-kind=run] figcaption:text("选中的这一次")`);
      await checkPosters("picked", ["run"]);
      await savePoster(page, posterImg("run"), `poster-run-${vp.name}.png`);
      await page.waitForTimeout(500);
      await page.screenshot({ path: join(out, `${vp.name}-gallery-picked.png`) });
    });

    await step("all-time poster", async () => {
      await page.getByRole("button", { name: "全部", exact: true }).click();
      await page.waitForSelector(".page:not(.is-loading)");
      await page.waitForSelector(`${posterImg("year")}[alt^="总计"]`, { timeout: 20000 });
      checkPng(`${vp.name} all-time poster`, await pngInfo(page, posterImg("year")));
      await savePoster(page, posterImg("year"), `poster-all-${vp.name}.png`);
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

    await step("app page with a Bearer access token", async () => {
      const p8 = await context.newPage();
      p8.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      p8.on("console", (m) => m.type() === "error" && errors.push(`console: ${m.text()}`));
      const auths = [];
      p8.on("request", (r) => r.url().includes("/v1/me/dashboard") && auths.push(r.headers().authorization ?? ""));
      await p8.addInitScript((t) => (window.__COACHW_AUTH__ = { accessToken: t }), TOKEN);
      await p8.goto(`${base}/app/dashboard`);
      await p8.waitForSelector(".hero .num");
      if (!auths.length || !auths.every((a) => a === `Bearer ${TOKEN}`)) fail(`${vp.name}: dashboard not asked with the Bearer token`);
      const kept = await p8.evaluate(() => ({ local: JSON.stringify({ ...localStorage }), href: location.href, bridge: typeof window.__COACHW_SET_AUTH__ }));
      if (kept.local.includes(TOKEN) || kept.href.includes(TOKEN)) fail(`${vp.name}: access token leaked to localStorage or the address`);
      if (kept.bridge !== "function") fail(`${vp.name}: window.__COACHW_SET_AUTH__ missing`);
      await p8.close();
    });

    await step("privacy policy", async () => {
      const p9 = await context.newPage();
      p9.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      p9.on("console", (m) => m.type() === "error" && errors.push(`console: ${m.text()}`));
      const res = await p9.goto(`${base}/privacy?lang=zh`);
      if (res?.status() !== 200) fail(`${vp.name}: /privacy answered ${res?.status()}`);
      await p9.getByRole("heading", { name: "隐私政策" }).waitFor();
      const ov = await overflow(p9);
      if (ov > 0) fail(`${vp.name}: /privacy horizontal overflow ${ov}px`);
      for (const p of await textProblems(p9, ".privacy")) fail(`${vp.name} privacy: ${p}`);
      await p9.screenshot({ path: join(out, `${vp.name}-privacy-zh.png`), fullPage: true });
      await p9.getByRole("button", { name: "English" }).click();
      await p9.getByRole("heading", { name: "Privacy Policy" }).waitFor();
      await p9.screenshot({ path: join(out, `${vp.name}-privacy-en.png`), fullPage: true });
      results.push({ viewport: vp.name, privacy: res?.status() });
      await p9.close();
    });

    /** Open one static page in a fresh tab: 200, no overflow, no overlapping text, both languages. */
    const staticPage = async (path, zh, en, check) => {
      const p = await context.newPage();
      p.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      p.on("console", (m) => m.type() === "error" && errors.push(`console: ${m.text()}`));
      const res = await p.goto(`${base}${path}?lang=zh`);
      if (res?.status() !== 200) fail(`${vp.name}: ${path} answered ${res?.status()}`);
      await p.getByRole("heading", { name: zh, level: 1 }).waitFor();
      const name = path.slice(1);
      for (const lang of ["zh", "en"]) {
        if (lang === "en") {
          await p.getByRole("button", { name: "English" }).click();
          await p.getByRole("heading", { name: en, level: 1 }).waitFor();
        }
        const ov = await overflow(p);
        if (ov > 0) fail(`${vp.name}: ${path} (${lang}) horizontal overflow ${ov}px`);
        for (const t of await textProblems(p, ".doc")) fail(`${vp.name} ${path} (${lang}): ${t}`);
        await p.screenshot({ path: join(out, `${vp.name}-${name}-${lang}.png`), fullPage: true });
      }
      const nav = await p.locator(".doc-nav a").evaluateAll((as) => as.map((a) => new URL(a.href).pathname));
      if (nav.join(" ") !== "/download /privacy /terms /support") {
        fail(`${vp.name}: ${path} footer links ${nav.join(" ")}`);
      }
      if (check) await check(p);
      results.push({ viewport: vp.name, page: path, status: res?.status() });
      await p.close();
    };

    await step("terms of service", () =>
      staticPage("/terms", "服务条款", "Terms of Service", async (p) => {
        const text = await p.locator("main").textContent();
        for (const w of ["auto-renew", "24 hours", "reportaproblem.apple.com"]) if (!text.includes(w)) fail(`${vp.name}: /terms lacks "${w}"`);
        if ((await p.locator('.privacy-card a[href^="/privacy"]').count()) !== 1) fail(`${vp.name}: /terms has no privacy policy link`);
      }),
    );

    await step("support", () =>
      staticPage("/support", "技术支持", "Support", async (p) => {
        if ((await p.locator(".faq").count()) !== 5) fail(`${vp.name}: /support does not have five questions`);
        const mail = await p.locator(".contact-btn").getAttribute("href");
        if (!mail?.startsWith("mailto:")) fail(`${vp.name}: /support has no contact link (${mail})`);
      }),
    );

    await step("download landing page", () =>
      staticPage("/download", "跑过的每一步，都值得被好好看见", "Every step you run deserves to be seen", async (p) => {
        await p.getByRole("button", { name: "中文" }).click();
        if ((await p.locator(".dl-feature").count()) !== 3) fail(`${vp.name}: /download does not show three features`);
        // live link or "coming soon", whichever lib/site.ts's APP_STORE_URL makes it
        const store = await p.locator("[data-testid=app-store]").evaluate((el) => ({ state: el.dataset.state, tag: el.tagName, href: el.getAttribute("href"), text: el.textContent }));
        const live = store.state === "live";
        if (live ? store.tag !== "A" || !/^https:\/\/apps\.apple\.com\//.test(store.href ?? "") || store.text !== "前往 App Store 下载" : store.tag !== "SPAN" || store.text !== "即将登陆 App Store") {
          fail(`${vp.name}: /download App Store button is inconsistent ${JSON.stringify(store)}`);
        }
        await p.locator("[data-testid=testflight]").waitFor();
        const og = await p.evaluate(() => Object.fromEntries([...document.querySelectorAll("meta[property^='og:'], meta[name^='twitter:']")].map((m) => [m.getAttribute("property") ?? m.getAttribute("name"), m.content])));
        for (const k of ["og:title", "og:description", "og:type", "twitter:card"]) if (!og[k]) fail(`${vp.name}: index.html lacks ${k}`);
        await p.screenshot({ path: join(out, `${vp.name}-download-first-screen.png`) });
      }),
    );

    await step("growth card at the bottom of the public page only", async () => {
      const p = await context.newPage();
      p.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      p.on("console", (m) => m.type() === "error" && errors.push(`console: ${m.text()}`));
      await p.goto(`${base}/u/demo`);
      await p.waitForSelector(".hero .num");
      const card = p.locator("[data-testid=growth-card]");
      await card.waitFor();
      const layout = await p.evaluate(() => {
        const c = document.querySelector("[data-testid=growth-card]").getBoundingClientRect();
        const bottomOf = (sel) => Math.max(...[...document.querySelectorAll(sel)].map((e) => e.getBoundingClientRect().bottom));
        return {
          top: c.top,
          above: Math.max(bottomOf(".map-card"), bottomOf(".heatmap, .heat-scroll"), bottomOf(".gallery-card"), bottomOf(".runs")),
          fixed: getComputedStyle(document.querySelector("[data-testid=growth-card]")).position,
          href: document.querySelector("[data-testid=growth-card]").getAttribute("href"),
        };
      });
      if (layout.top < layout.above) fail(`${vp.name}: growth card overlaps the page content ${JSON.stringify(layout)}`);
      if (layout.fixed === "fixed" || layout.fixed === "sticky") fail(`${vp.name}: growth card floats over the page`);
      if (layout.href !== "/download") fail(`${vp.name}: growth card links to ${layout.href}`);
      for (const t of await textProblems(p, "[data-testid=growth-card]")) fail(`${vp.name} growth card: ${t}`);
      await card.scrollIntoViewIfNeeded();
      await card.screenshot({ path: join(out, `${vp.name}-growth-card.png`) });
      await p.screenshot({ path: join(out, `${vp.name}-public-bottom.png`) });
      await card.click();
      await p.waitForURL(/\/download$/);
      await p.locator(".dl-headline").waitFor();

      const inApp = await context.newPage();
      inApp.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      await inApp.addInitScript(([i, a]) => (window.__COACHW_AUTH__ = { inviteCode: i, athleteId: a }), [INVITE, ATHLETE]);
      await inApp.goto(`${base}/app/dashboard`);
      await inApp.waitForSelector(".hero .num");
      await inApp.waitForSelector(".foot");
      if (await inApp.locator("[data-testid=growth-card]").count()) fail(`${vp.name}: the in-app page shows the download card`);
      if ((await inApp.locator("main").textContent()).includes("10 秒生成你的专属跑步主页")) fail(`${vp.name}: the in-app page shows download copy`);
      results.push({ viewport: vp.name, growthCard: layout });
      await inApp.close();
      await p.close();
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
      await waitGallery(p4);
      await p4.getByRole("button", { name: "一键分享 / 保存海报" }).click();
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

    await step("app page paints injected boot data before the API answers", async () => {
      const p5 = await context.newPage();
      p5.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      p5.on("console", (m) => m.type() === "error" && errors.push(`console: ${m.text()}`));
      const held = [];
      await p5.route("**/v1/me/dashboard**", (route) => void held.push(route)); // never answered during the check
      await p5.addInitScript(([i, a, boot]) => {
        window.__COACHW_AUTH__ = { inviteCode: i, athleteId: a };
        window.__COACHW_BOOT_DATA__ = boot;
      }, [INVITE, ATHLETE, dashboardOf(runs, "all", { handle: "demo", display_name: "" })]);
      await p5.goto(`${base}/app/dashboard`);
      await p5.waitForSelector(".hero .num", { timeout: 3000 });
      if (!held.length) fail(`${vp.name}: boot data check did not hold the API request`);
      await waitGallery(p5);
      await p5.unrouteAll({ behavior: "ignoreErrors" });
      for (const r of held) await r.abort().catch(() => {});
      await p5.close();
    });

    await step("app reopens from the local copy and switches years with the API held", async () => {
      const p6 = await context.newPage();
      p6.on("pageerror", (e) => errors.push(`pageerror: ${e.message}`));
      await p6.addInitScript(([i, a]) => (window.__COACHW_AUTH__ = { inviteCode: i, athleteId: a }), [INVITE, ATHLETE]);
      await p6.goto(`${base}/app/dashboard`);
      await p6.waitForSelector(".hero .num");
      // the other years are filled in the background
      await p6.waitForFunction(() => Object.keys(localStorage).filter((k) => k.startsWith("coachw.dash.v1.")).length >= 3, null, { timeout: 15000 });
      const held = [];
      await p6.route("**/v1/me/dashboard**", (route) => void held.push(route));
      await p6.reload();
      await p6.waitForSelector(".hero .num", { timeout: 3000 });
      // measured in the page: from the tap to the 2025 numbers on screen, with the API not answering
      const ms = await p6.evaluate(
        () =>
          new Promise((resolve, reject) => {
            const chip = [...document.querySelectorAll(".chip")].find((c) => c.textContent === "2025");
            const t0 = performance.now();
            const done = () => document.querySelector(".chip.on")?.textContent === "2025" && !document.querySelector(".page.is-loading") && /2025/.test(document.querySelector(".story-sub")?.textContent ?? "");
            const obs = new MutationObserver(() => done() && (obs.disconnect(), resolve(Math.round(performance.now() - t0))));
            obs.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true });
            setTimeout(() => reject(new Error("2025 not shown from the local copy within 3 s")), 3000);
            chip.click();
          }),
      );
      results.push({ viewport: vp.name, cachedYearSwitchMs: ms, heldRequests: held.length });
      if (ms > 300) fail(`${vp.name}: cached year switch took ${ms} ms`);
      if (!held.length) fail(`${vp.name}: cached reopen did not hold the API request`);
      await p6.screenshot({ path: join(out, `${vp.name}-app-cached-2025.png`) });
      await p6.unrouteAll({ behavior: "ignoreErrors" });
      for (const r of held) await r.abort().catch(() => {});
      await p6.close();
    });

    await step("app page feels native: no zoom, no selection", async () => {
      const p7 = await context.newPage();
      await p7.addInitScript(([i, a]) => (window.__COACHW_AUTH__ = { inviteCode: i, athleteId: a }), [INVITE, ATHLETE]);
      await p7.goto(`${base}/app/dashboard`);
      await p7.waitForSelector(".hero .num");
      const shell = await p7.evaluate(() => {
        const cs = getComputedStyle(document.documentElement);
        return {
          inApp: document.documentElement.classList.contains("in-app"),
          touch: cs.touchAction,
          select: cs.userSelect || cs.webkitUserSelect,
          viewport: document.querySelector("meta[name=viewport]")?.content ?? "",
        };
      });
      if (!shell.inApp || shell.touch !== "pan-x pan-y" || shell.select !== "none") fail(`${vp.name}: app page not locked ${JSON.stringify(shell)}`);
      for (const part of ["maximum-scale=1.0", "user-scalable=no", "viewport-fit=cover"]) if (!shell.viewport.includes(part)) fail(`${vp.name}: viewport lacks ${part}`);
      const pub = await p7.evaluate(async (b) => {
        const w = window.open(`${b}/u/demo`);
        await new Promise((r) => setTimeout(r, 800));
        const r = w ? w.document.documentElement.classList.contains("in-app") : null;
        w?.close();
        return r;
      }, base);
      if (pub) fail(`${vp.name}: the public page got the in-app lock`);
      await p7.close();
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
      await page.getByText("你的第一条荧光轨迹正在路上").waitFor();
      if (await page.locator("[data-testid=auto-poster]").count()) fail(`${vp.name}: posters on an empty page`);
      await page.screenshot({ path: join(out, `${vp.name}-empty.png`) });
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
for (const r of results) if (r.cachedYearSwitchMs !== undefined) console.log(`  ${r.viewport} cached year switch with the API held: ${r.cachedYearSwitchMs} ms`);
if (failures.length) {
  console.error(`smoke: ${failures.length} failure(s)`);
  for (const f of failures) console.error(`  - ${f}`);
  process.exit(1);
}
console.log(`smoke: ok (${results.filter((r) => r.step).length} steps on 390×844 and 1280×800, 0 console errors, 0 overflow)`);
