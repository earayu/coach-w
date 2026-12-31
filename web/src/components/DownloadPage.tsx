// The landing page at /download (COCH-49): where a friend's public running page and posters send
// new runners. One feeling, three things the app does, and the way in (App Store soon, TestFlight now).

import { APP_STORE_URL, TESTFLIGHT_URL, supportMail, type Lang } from "../lib/site";
import { DocShell, useLang } from "./DocShell";

interface Feature {
  id: "sync" | "poster" | "coach";
  title: string;
  body: string;
}

interface Copy {
  eyebrow: string;
  headline: string;
  sub: string;
  features: Feature[];
  storeSoon: string;
  storeLive: string;
  testflight: string;
  testflightSubject: string;
  note: string;
}

export const DOWNLOAD: Record<Lang, Copy> = {
  zh: {
    eyebrow: "Coach W · 跑步主页与 AI 语音陪跑",
    headline: "跑过的每一步，都值得被好好看见",
    sub: "连接 Apple 健康，你的每一次奔跑都会变成发光的轨迹、热力图和海报；跑步时，还有懂你的教练在耳边陪着。",
    features: [
      { id: "sync", title: "10 秒同步，点亮你的轨迹", body: "连接 Apple 健康，10 秒自动同步跑步，生成荧光轨迹地图与年度打卡热力图。" },
      { id: "poster", title: "零点击，海报自己画好", body: "每次跑完、每个年度，高清分享海报都已经准备好，一键保存或发给朋友。" },
      { id: "coach", title: "4 位 AI 教练，实时语音陪跑", body: "温和私教、硬核备赛、轻松跑友、极速配速员，性格各异，在耳机里陪你跑完每一公里。" },
    ],
    storeSoon: "即将登陆 App Store",
    storeLive: "前往 App Store 下载",
    testflight: "申请 TestFlight 内测",
    testflightSubject: "申请 Coach W TestFlight 内测",
    note: "支持 iPhone 与 Apple Watch。跑步数据、地图、热力图和海报永久免费；轨迹起终点自动隐藏，主页默认不公开。",
  },
  en: {
    eyebrow: "Coach W · Running page & AI voice coach",
    headline: "Every step you run deserves to be seen",
    sub: "Connect Apple Health and every run becomes a glowing route, a heatmap and a poster. While you run, a coach who gets you is right in your ear.",
    features: [
      { id: "sync", title: "Synced in 10 seconds", body: "Connect Apple Health and your runs sync in about 10 seconds into glowing route maps and a yearly heatmap." },
      { id: "poster", title: "Posters, zero taps", body: "After every run and every year, an HD share poster is already drawn. Save it or send it with one tap." },
      { id: "coach", title: "4 AI coaches, live in your ear", body: "A gentle coach, a race-prep drill sergeant, an easy-going running buddy and a pacer. Pick the one who runs with you." },
    ],
    storeSoon: "Coming soon to the App Store",
    storeLive: "Download on the App Store",
    testflight: "Join the TestFlight beta",
    testflightSubject: "Coach W TestFlight beta",
    note: "For iPhone and Apple Watch. Stats, maps, heatmaps and posters are free forever; route ends are hidden and your page is private by default.",
  },
};

const TITLES: Record<Lang, string> = { zh: "Coach W · 跑过的每一步，都值得被好好看见", en: "Coach W · Every step you run deserves to be seen" };

function FeatureIcon({ id }: { id: Feature["id"] }) {
  const common = { fill: "none", stroke: "currentColor", "stroke-width": 2, "stroke-linecap": "round", "stroke-linejoin": "round" } as const;
  return (
    <svg class="feature-icon" viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
      {id === "sync" && <path {...common} d="M4 18c3-1 4-6 7-7s4 3 6 1 2-6 3-7M4 6h4M16 18h4" />}
      {id === "poster" && (
        <>
          <rect {...common} x="6" y="3" width="12" height="18" rx="2" />
          <path {...common} d="M9 15l2-3 2 2 2-4" />
        </>
      )}
      {id === "coach" && <path {...common} d="M3 12h2M7 8v8M11 5v14M15 9v6M19 11v2" />}
    </svg>
  );
}

/** A glowing route drawn as inline SVG: the page's one picture, made up, no real place. */
function HeroRoute() {
  return (
    <svg class="dl-route" viewBox="0 0 320 180" aria-hidden="true">
      <defs>
        <linearGradient id="dl-g" x1="0" x2="1">
          <stop offset="0" stop-color="#c6ff3d" />
          <stop offset="1" stop-color="#3dffa8" />
        </linearGradient>
      </defs>
      <path class="glow" d="M24 140c30-6 40-58 78-62s42 40 78 34 30-72 70-78 44 30 46 50" />
      <path class="core" d="M24 140c30-6 40-58 78-62s42 40 78 34 30-72 70-78 44 30 46 50" stroke="url(#dl-g)" />
      <circle cx="296" cy="84" r="4" fill="#3dffa8" />
    </svg>
  );
}

interface CtaProps {
  copy: Copy;
  /** "" before launch: a quiet "coming soon" badge instead of a link. */
  appStoreUrl: string;
  /** "" before the public beta link exists: the button mails us for an invite. */
  testflightUrl: string;
}

/** The way in: App Store (live link or "coming soon") and TestFlight. Links come in as props so
 * both states can be tested whatever lib/site.ts holds today. */
export function StoreCtas({ copy, appStoreUrl, testflightUrl }: CtaProps) {
  return (
    <div class="dl-ctas">
      {appStoreUrl ? (
        <a class="btn primary dl-cta" href={appStoreUrl} data-testid="app-store" data-state="live">
          {copy.storeLive}
        </a>
      ) : (
        <span class="btn dl-cta dl-soon" aria-disabled="true" data-testid="app-store" data-state="soon">
          {copy.storeSoon}
        </span>
      )}
      <a class={`btn ${appStoreUrl ? "" : "primary"} dl-cta`} href={testflightUrl || supportMail(copy.testflightSubject)} data-testid="testflight">
        {copy.testflight}
      </a>
    </div>
  );
}

export function DownloadPage() {
  const [lang, setLang] = useLang(TITLES);
  const c = DOWNLOAD[lang];
  return (
    <DocShell lang={lang} onLang={setLang} kind="download">
      <section class="dl-hero">
        <p class="dl-eyebrow">{c.eyebrow}</p>
        <h1 class="dl-headline">{c.headline}</h1>
        <p class="dl-sub">{c.sub}</p>
        <HeroRoute />
        <StoreCtas copy={c} appStoreUrl={APP_STORE_URL} testflightUrl={TESTFLIGHT_URL} />
      </section>
      <section class="dl-features" aria-label={lang === "zh" ? "核心功能" : "Features"}>
        {c.features.map((f) => (
          <article class="card dl-feature" key={f.id}>
            <FeatureIcon id={f.id} />
            <h2>{f.title}</h2>
            <p>{f.body}</p>
          </article>
        ))}
      </section>
      <p class="muted small dl-note">{c.note}</p>
    </DocShell>
  );
}

/** The quiet card at the very bottom of a public running page: one line, one link to /download. */
export function GrowthCard() {
  return (
    <a class="growth-card" href="/download" data-testid="growth-card">
      <span class="growth-mark" aria-hidden="true">
        <svg viewBox="0 0 32 32" width="18" height="18">
          <path d="M6 9l5 14 5-10 5 10 5-14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
      </span>
      <span class="growth-text">用 Coach W 连接 Apple Health，10 秒生成你的专属跑步主页</span>
      <span class="growth-arrow" aria-hidden="true">
        →
      </span>
    </a>
  );
}
