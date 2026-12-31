// The frame of the static pages (/privacy, /terms, /support, /download): the brand, a 中文 / English
// switch and the links between them. No request, no credentials: anyone, App Review included, can read them.

import type { ComponentChildren } from "preact";
import { useCallback, useEffect, useState } from "preact/hooks";
import { initialLang, type Lang } from "../lib/site";

/** The address with `?lang=` set to `lang`, other query params and the hash kept. */
export function urlWithLang(href: string, lang: Lang): string {
  const url = new URL(href);
  url.searchParams.set("lang", lang);
  return `${url.pathname}${url.search}${url.hash}`;
}

export function useLang(titles: Record<Lang, string>): [Lang, (l: Lang) => void] {
  const [lang, setLangState] = useState<Lang>(() => initialLang(window.location.search, navigator.languages ?? [navigator.language]));
  // a language picked by hand goes into the address, so a refresh or a shared link keeps it
  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    window.history.replaceState(window.history.state, "", urlWithLang(window.location.href, l));
  }, []);
  useEffect(() => {
    document.title = titles[lang];
    document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
  }, [lang, titles]);
  return [lang, setLang];
}

const LINKS: Record<Lang, { href: string; label: string }[]> = {
  zh: [
    { href: "/download", label: "下载" },
    { href: "/privacy", label: "隐私政策" },
    { href: "/terms", label: "服务条款" },
    { href: "/support", label: "技术支持" },
  ],
  en: [
    { href: "/download", label: "Download" },
    { href: "/privacy", label: "Privacy" },
    { href: "/terms", label: "Terms" },
    { href: "/support", label: "Support" },
  ],
};

/** Keeps the chosen language when moving between the pages. */
function hrefIn(href: string, lang: Lang): string {
  return `${href}?lang=${lang}`;
}

export function BrandMark({ size = 22 }: { size?: number }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden="true">
      <path d="M6 9l5 14 5-10 5 10 5-14" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" />
    </svg>
  );
}

interface Props {
  lang: Lang;
  onLang: (l: Lang) => void;
  /** e.g. "privacy": the page's own class, next to the shared "doc". */
  kind: string;
  children: ComponentChildren;
}

export function DocShell({ lang, onLang, kind, children }: Props) {
  const here = window.location.pathname;
  return (
    <main class={`page doc ${kind}`} lang={lang === "zh" ? "zh-CN" : "en"}>
      <header class="top">
        <a class="brand" href={hrefIn("/download", lang)} aria-label="Coach W">
          <BrandMark />
          COACH <span>W</span>
        </a>
        <div class="lang" role="group" aria-label="Language">
          <button class={`chip ${lang === "zh" ? "on" : ""}`} aria-pressed={lang === "zh"} onClick={() => onLang("zh")}>
            中文
          </button>
          <button class={`chip ${lang === "en" ? "on" : ""}`} aria-pressed={lang === "en"} onClick={() => onLang("en")}>
            English
          </button>
        </div>
      </header>
      {children}
      <nav class="doc-nav" aria-label={lang === "zh" ? "站点导航" : "Site"}>
        {LINKS[lang].map((l) => (
          <a key={l.href} href={hrefIn(l.href, lang)} aria-current={here === l.href ? "page" : undefined}>
            {l.label}
          </a>
        ))}
      </nav>
      <p class="doc-copy muted small">© 2027 Coach W</p>
    </main>
  );
}
