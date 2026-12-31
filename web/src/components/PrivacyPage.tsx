// The privacy policy at /privacy (COCH-42): what App Store review and every runner can read
// before signing in. Plain facts about what the app and the server do today; keep it in step
// with docs/spec.md (11, 11.2) and the account deletion in server/src/coachw/api/auth.py.

import { useEffect, useState } from "preact/hooks";

export type Lang = "zh" | "en";

interface Section {
  title: string;
  points: string[];
}

interface Copy {
  heading: string;
  updated: string;
  intro: string;
  sections: Section[];
  footer: string;
}

export const UPDATED = "2027-01-01";

export const PRIVACY: Record<Lang, Copy> = {
  zh: {
    heading: "隐私政策",
    updated: `更新于 ${UPDATED}`,
    intro: "Coach W 是陪你跑步的 AI 语音教练。我们只收集让它工作所必需的数据，不卖数据、不投广告、不做跨应用追踪。",
    sections: [
      {
        title: "Apple 健康（HealthKit）",
        points: [
          "同步只读取跑步相关数据：距离、时长、配速、心率和路线，用来生成你的跑步主页、让教练了解你最近的训练。",
          "同步需要你在 App 里授权并开启，随时可以在 iPhone 的「健康」App 或系统设置里关闭 Coach W 的访问权限。",
          "用 Apple Watch 上的 Coach W 记录的跑步，会作为体能训练保存到你自己的「健康」App。",
          "健康数据不会用于广告，也不会提供给任何第三方做营销。",
        ],
      },
      {
        title: "公开主页与位置",
        points: [
          "跑步主页默认不公开，只有你自己能看；你主动打开后，别人才能通过你的主页链接看到。",
          "所有展示出来的路线都会自动隐去起点和终点周围 200 米，家和公司的位置不会出现在地图上。",
          "原始路线只保存在服务器上，用于重新计算隐去范围，从不对外展示。",
        ],
      },
      {
        title: "AI 语音陪跑",
        points: [
          "你说的话会实时传到云端做语音识别和生成回答，服务器不保存录音。",
          "对话的文字记录保存在我们的服务器上，用来让教练接上之前的话题、记住你交代的偏好，并帮助我们改进教练。",
          "服务器日志不记录心率、坐标和对话内容。",
          "断网时的录音只存在你的手机上，转成文字后即删除。",
        ],
      },
      {
        title: "账号与永久注销",
        points: [
          "你可以用「通过 Apple 登录」创建账号，我们不会拿到你的密码。",
          "在 App 内一键注销后，账号、跑步记录与路线、教练记忆、对话记录和所有登录会话都会被永久删除，公开主页立即下线，无法恢复。",
        ],
      },
      {
        title: "我们不做的事",
        points: ["不出售或出租你的个人数据。", "不接入广告和第三方跟踪 SDK。", "App 不持有任何 AI 服务的密钥，所有调用都经过我们的服务器。"],
      },
    ],
    footer: "如果这份政策有变化，我们会更新本页并修改上方的日期。",
  },
  en: {
    heading: "Privacy Policy",
    updated: `Updated ${UPDATED}`,
    intro:
      "Coach W is an AI voice coach for your runs. We collect only what it needs to work. We never sell your data, show ads or track you across apps.",
    sections: [
      {
        title: "Apple Health (HealthKit)",
        points: [
          "Sync only reads running data: distance, duration, pace, heart rate and route, to build your running page and let the coach know your recent training.",
          "Sync starts only after you grant access in the app. You can revoke Coach W's access at any time in the Health app or in iPhone Settings.",
          "Runs you record with Coach W on Apple Watch are saved as workouts to your own Health app.",
          "Health data is never used for advertising or shared with anyone for marketing.",
        ],
      },
      {
        title: "Public page and location",
        points: [
          "Your running page is private by default. Others can see it only after you make it public and share its link.",
          "Every route shown is automatically trimmed by 200 m around its start and finish, so your home or office never appears on the map.",
          "The original route stays on our server, used only to recompute that trimming, and is never shown.",
        ],
      },
      {
        title: "AI voice coaching",
        points: [
          "What you say is streamed to cloud speech recognition and AI services to produce the coach's reply. The server does not keep recordings.",
          "Text transcripts of your conversations are kept on our server so the coach can pick up where you left off, remember the preferences you asked it to, and so we can improve it.",
          "Server logs never contain your heart rate, coordinates or conversations.",
          "Audio recorded while you are offline stays on your phone and is deleted once transcribed.",
        ],
      },
      {
        title: "Account and permanent deletion",
        points: [
          "You can create an account with Sign in with Apple. We never see your password.",
          "Delete your account in the app with one tap: your account, runs and routes, coach memories, conversation transcripts and all sign-in sessions are permanently erased, and your public page goes offline at once. This cannot be undone.",
        ],
      },
      {
        title: "What we never do",
        points: [
          "Sell or rent your personal data.",
          "Include advertising or third-party tracking SDKs.",
          "Put AI service keys in the app: every request goes through our server.",
        ],
      },
    ],
    footer: "If this policy changes, we will update this page and the date above.",
  },
};

export function initialLang(search: string, languages: readonly string[]): Lang {
  const asked = new URLSearchParams(search).get("lang");
  if (asked === "en" || asked === "zh") return asked;
  return languages.some((l) => l.toLowerCase().startsWith("zh")) || !languages.length ? "zh" : languages[0].toLowerCase().startsWith("en") ? "en" : "zh";
}

export function PrivacyPage() {
  const [lang, setLang] = useState<Lang>(() => initialLang(window.location.search, navigator.languages ?? [navigator.language]));
  const c = PRIVACY[lang];

  useEffect(() => {
    document.title = lang === "zh" ? "Coach W · 隐私政策" : "Coach W · Privacy Policy";
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  }, [lang]);

  return (
    <main class="page privacy" lang={lang === "zh" ? "zh-CN" : "en"}>
      <header class="top">
        <div class="brand">
          <svg viewBox="0 0 32 32" width="22" height="22" aria-hidden="true">
            <path d="M6 9l5 14 5-10 5 10 5-14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" />
          </svg>
          COACH <span>W</span>
        </div>
        <div class="lang" role="group" aria-label="Language">
          <button class={`chip ${lang === "zh" ? "on" : ""}`} aria-pressed={lang === "zh"} onClick={() => setLang("zh")}>
            中文
          </button>
          <button class={`chip ${lang === "en" ? "on" : ""}`} aria-pressed={lang === "en"} onClick={() => setLang("en")}>
            English
          </button>
        </div>
      </header>
      <section class="privacy-hero">
        <h1>{c.heading}</h1>
        <p class="muted small">{c.updated}</p>
        <p class="privacy-intro">{c.intro}</p>
      </section>
      {c.sections.map((s) => (
        <section class="card privacy-card" key={s.title}>
          <h2>{s.title}</h2>
          <ul>
            {s.points.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </section>
      ))}
      <p class="muted small privacy-foot">{c.footer}</p>
    </main>
  );
}
