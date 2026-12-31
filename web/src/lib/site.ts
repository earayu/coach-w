// Public facts the static pages (/privacy, /terms, /support, /download) share. Keep them in step
// with docs/app-store-release.md and what App Store Connect lists.

/** The one official site, also what App Review opens. */
export const SITE = "https://coach.apemind.ai";

/** Where runners and App Review write to. Must be a monitored mailbox before submission. */
export const SUPPORT_EMAIL = "support@apemind.ai";

/** The public TestFlight invite link; "" until Apple approves the external beta, then a mail asks for an invite. */
export const TESTFLIGHT_URL = "";

/** The App Store page; "" until the app is live, then the badge reads "coming soon". */
export const APP_STORE_URL = "";

/** The two auto-renewing Pro subscriptions (apple/CoachW.storekit, server COCH-45). */
export const PRO_PRODUCTS = ["com.earayu.coachw.pro.monthly", "com.earayu.coachw.pro.yearly"] as const;

export type Lang = "zh" | "en";

/** `?lang=` first, then the phone's languages; Chinese unless the phone prefers English. */
export function initialLang(search: string, languages: readonly string[]): Lang {
  const asked = new URLSearchParams(search).get("lang");
  if (asked === "en" || asked === "zh") return asked;
  if (!languages.length || languages.some((l) => l.toLowerCase().startsWith("zh"))) return "zh";
  return languages[0].toLowerCase().startsWith("en") ? "en" : "zh";
}

export function supportMail(subject: string): string {
  return `mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent(subject)}`;
}
