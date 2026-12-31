// Technical support at /support (COCH-49): the App Store support URL. The five questions runners ask
// most, each answered with the exact place in the app (apple/iOS/Settings/SettingsView.swift,
// Data/PublicProfileSheet.swift, Billing/ProPaywallView.swift), and a way to reach us.

import { SUPPORT_EMAIL, supportMail, type Lang } from "../lib/site";
import { DocShell, useLang } from "./DocShell";

interface Faq {
  id: string;
  q: string;
  a: string[];
}

interface Copy {
  heading: string;
  intro: string;
  faqs: Faq[];
  contactTitle: string;
  contactBody: string;
  contactButton: string;
  contactSubject: string;
  contactTip: string;
}

export const SUPPORT: Record<Lang, Copy> = {
  zh: {
    heading: "技术支持",
    intro: "跑步时遇到问题？下面是跑者问得最多的 5 个问题。没找到答案，直接写信给我们。",
    faqs: [
      {
        id: "sync",
        q: "如何同步 Apple 健康里的跑步记录？",
        a: [
          "打开 App 的「数据」页，点右上角齿轮进入「设置」，打开「自动同步跑步」，并在弹出的「健康」授权里允许读取体能训练和路线。",
          "之后 Apple 健康里的跑步（包括手表自带「体能训练」记的）会在跑完几分钟内自动同步，不用开着 App。",
          "想补上以前的跑步，点「重新同步全部跑步」；已经同步过的不会重复。",
        ],
      },
      {
        id: "trim",
        q: "为什么轨迹的起点和终点会自动隐藏 200 米？",
        a: [
          "跑步常常从家门口或公司楼下出发。为了不让别人从地图上看出这些地方，所有展示出来的轨迹都会自动隐去起点和终点周围 200 米。",
          "这一段的距离和时间仍然算进你的统计，只是不画在地图上；原始路线从不对外展示。",
        ],
      },
      {
        id: "public",
        q: "如何开启或关闭公开跑步主页？",
        a: [
          "跑步主页默认不公开。在「数据」页点右上角的分享按钮，起一个短名，打开「公开我的跑步主页」并保存，就能复制链接发给朋友。",
          "想收回时，回到同一处关掉开关并保存，链接会立刻失效。",
        ],
      },
      {
        id: "coach",
        q: "如何切换跑步教练？如何恢复购买？",
        a: [
          "换教练：在「AI 教练」页点左上角的「换教练」，在林教练、雷教练、小满、阿风中挑一位，下次接通时生效。",
          "恢复购买：Pro 跟着购买时的 Coach W 账号走。换手机或重装 App 后，请先登录原 Coach W 账号，再进入「设置」→「会员与语音额度」，用原购买时的 Apple ID 点「恢复购买」。",
          "取消订阅：在 iPhone「设置」→ 你的 Apple ID →「订阅」里关闭 Coach W Pro 的自动续订，至少在到期前 24 小时操作。",
        ],
      },
      {
        id: "delete",
        q: "如何一键永久注销账号并删除数据？",
        a: [
          "进入「设置」→「账号」，点「注销账号」并确认。你的账号、全部跑步记录与路线、教练记忆、对话记录和公开主页都会被永久删除，无法恢复。",
          "Apple 健康里的记录不受影响。注销不会自动取消 Apple 订阅，请先在 Apple ID 的订阅设置里关闭自动续订。",
        ],
      },
    ],
    contactTitle: "联系我们",
    contactBody: `写信到 ${SUPPORT_EMAIL}，我们通常在 1–2 个工作日内回复。`,
    contactButton: "发邮件给我们",
    contactSubject: "Coach W 技术支持",
    contactTip: "描述问题时，附上「设置」→「帮助」里的设备编号能让我们更快定位；诊断日志不含心率、位置和聊天内容，可以放心分享。",
  },
  en: {
    heading: "Support",
    intro: "Something not working on your run? Here are the five questions runners ask most. If yours is not here, write to us.",
    faqs: [
      {
        id: "sync",
        q: "How do I sync my runs from Apple Health?",
        a: [
          "Open the Data tab (「数据」), tap the gear at the top right to open Settings, turn on Auto-sync runs (「自动同步跑步」), and allow access to workouts and routes when the Health prompt appears.",
          "From then on, runs in Apple Health (including those recorded by the Workout app on Apple Watch) sync within minutes after you finish, without keeping the app open.",
          "To bring in older runs, tap Resync all runs (「重新同步全部跑步」). Runs already synced are never duplicated.",
        ],
      },
      {
        id: "trim",
        q: "Why are the first and last 200 m of my routes hidden?",
        a: [
          "Runs often start at your front door or office. So that nobody can find those places on a map, every route shown hides 200 m around its start and finish.",
          "That stretch still counts in your distance and time; it is just not drawn. The original route is never shown to anyone.",
        ],
      },
      {
        id: "public",
        q: "How do I make my running page public, or private again?",
        a: [
          "Your running page is private by default. On the Data tab, tap the share button at the top right, pick a short name, turn on Make my running page public (「公开我的跑步主页」) and save; then copy the link for your friends.",
          "To take it back, turn the switch off in the same place and save. The link stops working at once.",
        ],
      },
      {
        id: "coach",
        q: "How do I switch coaches, or restore my purchase?",
        a: [
          "Switch coach: on the AI Coach tab (「AI 教练」), tap Switch coach (「换教练」) at the top left and pick one of the four coaches. The new coach joins your next session.",
          "Restore purchase: Pro belongs to the Coach W account it was bought with. On a new phone or after reinstalling, sign in with that original Coach W account first, then go to Settings → Membership & voice minutes (「会员与语音额度」) and tap Restore Purchases (「恢复购买」) with the Apple ID used for the purchase.",
          "Cancel: in iPhone Settings → your Apple ID → Subscriptions, turn off auto-renew for Coach W Pro at least 24 hours before it renews.",
        ],
      },
      {
        id: "delete",
        q: "How do I permanently delete my account and data?",
        a: [
          "Go to Settings → Account (「账号」), tap Delete Account (「注销账号」) and confirm. Your account, every run and route, coach memories, conversation transcripts and public page are erased for good. This cannot be undone.",
          "Records in Apple Health are not touched. Deleting your account does not cancel your Apple subscription; turn off auto-renew in your Apple ID subscription settings first.",
        ],
      },
    ],
    contactTitle: "Contact us",
    contactBody: `Write to ${SUPPORT_EMAIL}. We usually reply within 1–2 business days.`,
    contactButton: "Email us",
    contactSubject: "Coach W support",
    contactTip:
      "Including the device ID from Settings → Help (「帮助」) helps us find the problem faster. Diagnostic logs never contain your heart rate, location or conversations.",
  },
};

const TITLES: Record<Lang, string> = { zh: "Coach W · 技术支持", en: "Coach W · Support" };

export function SupportPage() {
  const [lang, setLang] = useLang(TITLES);
  const c = SUPPORT[lang];
  return (
    <DocShell lang={lang} onLang={setLang} kind="privacy support">
      <section class="privacy-hero">
        <h1>{c.heading}</h1>
        <p class="privacy-intro">{c.intro}</p>
      </section>
      {c.faqs.map((f, i) => (
        <section class="card privacy-card faq" id={f.id} key={f.id}>
          <h2>
            <span class="faq-n num">{String(i + 1).padStart(2, "0")}</span>
            {f.q}
          </h2>
          <ul>
            {f.a.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </section>
      ))}
      <section class="card contact-card" aria-labelledby="contact">
        <h2 id="contact">{c.contactTitle}</h2>
        <p class="doc-para">{c.contactBody}</p>
        <a class="btn primary contact-btn" href={supportMail(c.contactSubject)}>
          {c.contactButton}
        </a>
        <p class="muted small doc-tip">{c.contactTip}</p>
      </section>
    </DocShell>
  );
}
