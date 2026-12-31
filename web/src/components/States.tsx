import type { ApiError } from "../lib/api";

type Kind = ApiError | "no_credentials" | "unknown" | "empty";

const COPY: Record<Kind, { title: string; body: string }> = {
  not_found: { title: "该跑步主页未公开或不存在", body: "请确认链接是否正确，或联系主人在 Coach W App 里公开主页。" },
  no_credentials: {
    title: "请在 Coach W App 内打开",
    body: "这里是 App 内的个人跑步主页。打开 Coach W，在「跑步主页」里即可查看。",
  },
  unauthorized: { title: "身份验证失败", body: "邀请码或运动者 ID 无效，请在 Coach W App 设置里检查后重新打开。" },
  forbidden: { title: "无权查看", body: "这个运动者 ID 不属于当前邀请码。" },
  network: { title: "网络不太好", body: "暂时连不上服务器，请稍后再试。" },
  server: { title: "服务器开小差了", body: "请稍后再试。" },
  unknown: { title: "页面不存在", body: "检查一下链接吧。" },
  empty: { title: "还没有跑步记录", body: "在 Coach W App 里同步 Apple 健康的跑步后，这里会自动出现你的数据。" },
};

export function Notice({ kind, onRetry }: { kind: Kind; onRetry?: () => void }) {
  const c = COPY[kind];
  return (
    <main class="notice" role="status">
      <div class="notice-mark" aria-hidden="true">
        <svg viewBox="0 0 48 48" width="56" height="56">
          <path d="M8 16l7 18 9-14 9 14 7-18" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
      </div>
      <h1>{c.title}</h1>
      <p>{c.body}</p>
      {onRetry && (
        <button class="btn" onClick={onRetry}>
          重试
        </button>
      )}
    </main>
  );
}

export function Skeleton() {
  return (
    <main class="page" aria-busy="true" aria-label="加载中">
      <div class="sk sk-title" />
      <div class="sk sk-chips" />
      <div class="sk sk-hero" />
      <div class="sk-grid">
        {Array.from({ length: 6 }, (_, i) => (
          <div class="sk sk-card" key={i} />
        ))}
      </div>
      <div class="sk sk-map" />
    </main>
  );
}
