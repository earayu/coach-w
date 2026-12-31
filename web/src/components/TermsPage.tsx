// The terms of service at /terms (COCH-49): what App Store Guideline 3.1.2 asks an auto-renewing
// subscription to state, next to the free features. Keep it in step with the paywall
// (apple/iOS/Billing/ProPaywallView.swift), Settings and docs/app-store-release.md.

import { SUPPORT_EMAIL, type Lang } from "../lib/site";
import { DocShell, useLang } from "./DocShell";
import { DocSections, UPDATED, type Section } from "./PrivacyPage";

interface Copy {
  heading: string;
  updated: string;
  intro: string;
  sections: Section[];
  privacyLead: string;
  privacyLink: string;
  footer: string;
}

export const TERMS: Record<Lang, Copy> = {
  zh: {
    heading: "服务条款",
    updated: `更新于 ${UPDATED}`,
    intro: "欢迎使用 Coach W。下载、登录或使用 Coach W App 与网站，即表示你同意本条款以及我们的隐私政策。",
    sections: [
      {
        title: "Coach W 提供什么",
        points: [
          "从 Apple 健康同步你的跑步，生成跑步主页：统计、荧光轨迹地图、年度热力图和分享海报。",
          "AI 语音陪跑：跑步时，你选择的教练在耳机里实时陪你、提醒你、鼓励你。",
        ],
      },
      {
        title: "永久免费的部分",
        points: [
          "跑步数据统计、轨迹地图、年度热力图、高清分享海报和公开跑步主页永久免费，不需要订阅。",
          "AI 语音陪跑每天都有免费体验时长，用完后第二天自动恢复。",
        ],
      },
      {
        title: "Coach W Pro 自动续期订阅",
        points: [
          "Coach W Pro 解锁每天更长的 AI 语音陪跑时长，提供包月和包年两种自动续期订阅，价格以 App 内购买页和 App Store 显示为准。",
          "确认购买时，费用从你的 Apple ID 账户扣除。",
          "订阅会自动续期：除非你在当前订阅期结束前至少 24 小时关闭自动续订，否则 Apple 会在当前期结束前 24 小时内按同样的周期和价格扣费续订。",
          "管理或取消：打开 iPhone「设置」→ 点你的 Apple ID 名字 →「订阅」→ Coach W Pro，关闭自动续订。取消后，当前已付费的订阅期内 Pro 仍然有效，到期后不再扣费。",
          "换了手机或重装 App：Pro 跟着购买时的 Coach W 账号走。请先登录原 Coach W 账号，再在「设置」→「会员与语音额度」里用原购买时的 Apple ID 点「恢复购买」。",
        ],
      },
      {
        title: "退款",
        points: [
          "所有付款都由 Apple 处理，我们无法直接退款。如需退款，请在 reportaproblem.apple.com 向 Apple 申请。",
          "Apple 批准退款后，对应的 Pro 权益会被收回，免费功能不受影响。",
        ],
      },
      {
        title: "账号与注销",
        points: [
          "你可以用「通过 Apple 登录」创建账号；请妥善保管你的 Apple ID。",
          "在 App「设置」→「账号」→「注销账号」可一键永久删除账号，以及全部跑步记录、路线、教练记忆、对话记录和公开主页，无法恢复。Apple 健康里的记录不受影响。",
          "注销账号不会自动取消 Apple 订阅：注销前请先在 Apple ID 的订阅设置里关闭自动续订。",
        ],
      },
      {
        title: "安全跑步",
        points: [
          "AI 教练的建议只用于日常训练参考，不构成医疗建议，也不能替代医生或专业教练。",
          "跑步时请留意路况和身体感受；出现胸闷、头晕、剧烈疼痛等不适时请立即停止并就医。",
          "请在安全的环境中使用耳机，遵守当地交通规则。",
        ],
      },
      {
        title: "使用规范",
        points: [
          "请勿利用 Coach W 骚扰他人、发布违法内容，或干扰、破解、逆向我们的服务。",
          "Coach W 的名称、界面和教练形象归 Coach W 所有；你的跑步数据始终属于你。",
          "本 App 同时适用 Apple 标准最终用户许可协议（Licensed Application End User License Agreement）。",
        ],
      },
    ],
    privacyLead: "我们如何收集和保护你的数据，请阅读",
    privacyLink: "隐私政策",
    footer: `条款如有变化，我们会更新本页并修改上方的日期。有任何问题，请写信到 ${SUPPORT_EMAIL}。`,
  },
  en: {
    heading: "Terms of Service",
    updated: `Updated ${UPDATED}`,
    intro: "Welcome to Coach W. By downloading, signing in to or using the Coach W app and website, you agree to these terms and to our Privacy Policy.",
    sections: [
      {
        title: "What Coach W offers",
        points: [
          "Syncs your runs from Apple Health into a running page: stats, glowing route maps, a yearly heatmap and share posters.",
          "AI voice coaching: while you run, the coach you pick talks with you live in your earphones.",
        ],
      },
      {
        title: "Free forever",
        points: [
          "Running stats, route maps, the yearly heatmap, HD share posters and your public running page are free forever, no subscription needed.",
          "AI voice coaching comes with free minutes every day, refilled the next day.",
        ],
      },
      {
        title: "Coach W Pro auto-renewing subscription",
        points: [
          "Coach W Pro unlocks longer AI voice coaching every day. It comes as a monthly or a yearly auto-renewing subscription; prices are shown in the app and on the App Store.",
          "Payment is charged to your Apple ID account at confirmation of purchase.",
          "The subscription renews automatically unless auto-renew is turned off at least 24 hours before the end of the current period. Your account is charged for renewal, at the same length and price, within 24 hours before the end of the current period.",
          "To manage or cancel: open iPhone Settings → tap your Apple ID name → Subscriptions → Coach W Pro, and turn off auto-renew. After cancelling, Pro stays active until the end of the period you paid for and is not charged again.",
          "New phone or reinstalled app: Pro belongs to the Coach W account it was bought with. Sign in with that original Coach W account first, then tap Restore Purchases (「恢复购买」) in Settings → Membership & voice minutes (「会员与语音额度」) with the Apple ID used for the purchase.",
        ],
      },
      {
        title: "Refunds",
        points: [
          "All payments are processed by Apple; we cannot issue refunds ourselves. To ask for one, visit reportaproblem.apple.com.",
          "Once Apple approves a refund, the Pro benefits it paid for are removed. Free features stay.",
        ],
      },
      {
        title: "Your account and deletion",
        points: [
          "You can create an account with Sign in with Apple; please keep your Apple ID secure.",
          "Delete your account in the app under Settings → Account → Delete Account (「设置」→「账号」→「注销账号」): your account, runs, routes, coach memories, conversation transcripts and public page are erased for good. Records in Apple Health are not touched.",
          "Deleting your account does not cancel your Apple subscription. Turn off auto-renew in your Apple ID subscription settings first.",
        ],
      },
      {
        title: "Run safely",
        points: [
          "The AI coach's advice is for everyday training only. It is not medical advice and does not replace a doctor or a professional coach.",
          "Watch the road and listen to your body. Stop at once and seek medical help if you feel chest pain, dizziness or sharp pain.",
          "Use earphones only where it is safe, and follow local traffic rules.",
        ],
      },
      {
        title: "Fair use",
        points: [
          "Do not use Coach W to harass others or post unlawful content, and do not disrupt, crack or reverse-engineer the service.",
          "The Coach W name, design and coach characters belong to Coach W. Your running data always belongs to you.",
          "Apple's standard Licensed Application End User License Agreement also applies to the app.",
        ],
      },
    ],
    privacyLead: "How we collect and protect your data is set out in our",
    privacyLink: "Privacy Policy",
    footer: `If these terms change, we will update this page and the date above. Questions? Write to ${SUPPORT_EMAIL}.`,
  },
};

const TITLES: Record<Lang, string> = { zh: "Coach W · 服务条款", en: "Coach W · Terms of Service" };

export function TermsPage() {
  const [lang, setLang] = useLang(TITLES);
  const c = TERMS[lang];
  return (
    <DocShell lang={lang} onLang={setLang} kind="privacy terms">
      <section class="privacy-hero">
        <h1>{c.heading}</h1>
        <p class="muted small">{c.updated}</p>
        <p class="privacy-intro">{c.intro}</p>
      </section>
      <DocSections sections={c.sections} />
      <section class="card privacy-card">
        <p class="doc-para">
          {c.privacyLead}{" "}
          <a class="doc-link" href={`/privacy?lang=${lang}`}>
            {c.privacyLink}
          </a>
          {lang === "zh" ? "。" : "."}
        </p>
      </section>
      <p class="muted small privacy-foot">{c.footer}</p>
    </DocShell>
  );
}
