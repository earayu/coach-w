// The privacy policy at /privacy (COCH-42): what App Store review and every runner can read
// before signing in. Plain facts about what the app and the server do today; keep it in step
// with docs/spec.md (11, 11.2) and the account deletion in server/src/coachw/api/auth.py.
// The third-party AI section is App Store Guideline 5.1.2(i) (COCH-53): it names the kinds of
// provider, never a model or vendor name, and matches the in-app consent prompt (COCH-54).

import { initialLang, type Lang } from "../lib/site";
import { DocShell, useLang } from "./DocShell";

export type { Lang };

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
        title: "AI 语音陪跑与第三方 AI 服务",
        points: [
          "AI 语音陪跑是可选功能。只有在你主动开启并明确同意后，才会把以下数据发送给我们使用的第三方云端语音识别、语音合成和大语言模型服务商：你说话的语音、与教练的对话文字，以及教练需要的训练摘要（如配速、心率、距离、时长）。",
          "这些第三方服务商仅将这些数据用于实时生成教练的语音回答，不得用于训练它们的模型或其他任何用途。我们不出售这些数据，也不用于广告或跨应用追踪。",
          "第一次使用语音陪跑前，App 会弹窗说明并征求你的明确同意；不同意就不会发送任何语音或对话。你可以随时在 App 的「设置」里撤回同意，撤回后不再使用 AI 语音，跑步记录、轨迹地图和分享海报等功能照常免费使用。",
          "服务器不保存录音。对话的文字记录保存在我们的服务器上，用来让教练接上之前的话题、记住你交代的偏好，并帮助我们改进教练。",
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
        points: [
          "不出售或出租你的个人数据。",
          "不接入广告和第三方跟踪 SDK。",
          "不把你的数据交给任何第三方训练模型。",
          "App 不持有任何 AI 服务的密钥，所有调用都经过我们的服务器。",
        ],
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
        title: "AI voice coaching and third-party AI services",
        points: [
          "AI voice coaching is optional. Only after you turn it on and explicitly agree do we send the following to the third-party cloud speech recognition, speech synthesis and large language model providers we use: your voice, the text of your conversation with the coach, and the training summary the coach needs (such as pace, heart rate, distance and duration).",
          "These third-party providers process this data only to produce the coach's live spoken replies, and may not use it to train their models or for any other purpose. We never sell it or use it for advertising or cross-app tracking.",
          "Before your first voice-coached run, the app explains this and asks for your explicit consent; if you decline, no voice or conversation is sent. You can withdraw consent at any time in the app's Settings: AI voice stops, and your run history, route maps and share posters stay free to use.",
          "The server does not keep recordings. Text transcripts of your conversations are kept on our server so the coach can pick up where you left off, remember the preferences you asked it to, and so we can improve it.",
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
          "Give your data to anyone to train their models.",
          "Put AI service keys in the app: every request goes through our server.",
        ],
      },
    ],
    footer: "If this policy changes, we will update this page and the date above.",
  },
};

export { initialLang };

const TITLES: Record<Lang, string> = { zh: "Coach W · 隐私政策", en: "Coach W · Privacy Policy" };

export function PrivacyPage() {
  const [lang, setLang] = useLang(TITLES);
  const c = PRIVACY[lang];
  return (
    <DocShell lang={lang} onLang={setLang} kind="privacy">
      <section class="privacy-hero">
        <h1>{c.heading}</h1>
        <p class="muted small">{c.updated}</p>
        <p class="privacy-intro">{c.intro}</p>
      </section>
      <DocSections sections={c.sections} />
      <p class="muted small privacy-foot">{c.footer}</p>
    </DocShell>
  );
}

export interface Section {
  title: string;
  points: string[];
}

/** Titled cards of plain sentences: the body of the privacy policy and the terms. */
export function DocSections({ sections }: { sections: Section[] }) {
  return (
    <>
      {sections.map((s) => (
        <section class="card privacy-card" key={s.title}>
          <h2>{s.title}</h2>
          <ul>
            {s.points.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}
