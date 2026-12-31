// Credentials for /app/dashboard (the iOS WebView, P1.3). Two kinds, the same two the server
// takes (server/src/coachw/api/deps.py, COCH-39):
//   - { accessToken, athleteId? }: the signed-in account (Sign in with Apple), sent as
//     `Authorization: Bearer <accessToken>`; the server takes the athlete from the token.
//   - { inviteCode, athleteId }: the installed builds, sent as X-Invite-Code + X-Athlete-Id.
//
// Never in a query string: query strings reach server logs and Referer headers. Sources, first
// match wins:
//   1. window.__COACHW_AUTH__, injected by the app before load
//   2. the URL fragment #invite=…&athlete=… (never sent to a server); removed at once with
//      history.replaceState so it is not left in history or copied with the address. An access
//      token is never taken from the address: one found there is removed and ignored.
//   3. sessionStorage, so a reload in the same WebView keeps working
//
// The app updates credentials without a reload by calling window.__COACHW_SET_AUTH__(next)
// (a silently refreshed access token, a sign-out with null), or by setting
// window.__COACHW_AUTH__ and dispatching "coachw:auth". An access token lives only in memory
// and sessionStorage: never localStorage, never the address, never the console.

export interface InviteCredentials {
  inviteCode: string;
  athleteId: string;
}

export interface BearerCredentials {
  accessToken: string;
  athleteId?: string;
}

export type Credentials = InviteCredentials | BearerCredentials;

declare global {
  interface Window {
    __COACHW_AUTH__?: Partial<InviteCredentials & BearerCredentials> | null;
    __COACHW_SET_AUTH__?: (next: unknown) => boolean;
  }
}

export const AUTH_EVENT = "coachw:auth";
const STORAGE_KEY = "coachw.auth";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
// a compact JWS: three base64url parts; nothing else is ever sent as a Bearer token
const JWT = /^[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+$/;
const MAX_TOKEN = 4096;
const TOKEN_KEYS = ["token", "access_token", "accessToken"];

export function isBearer(creds: Credentials): creds is BearerCredentials {
  return "accessToken" in creds;
}

export function validCredentials(value: unknown): Credentials | null {
  if (!value || typeof value !== "object") return null;
  const v = value as Partial<InviteCredentials & BearerCredentials>;
  if (typeof v.accessToken === "string") {
    const token = v.accessToken.trim();
    if (!token || token.length > MAX_TOKEN || !JWT.test(token)) return null;
    const athlete = typeof v.athleteId === "string" ? v.athleteId.trim() : "";
    return athlete && UUID.test(athlete) ? { accessToken: token, athleteId: athlete } : { accessToken: token };
  }
  if (typeof v.inviteCode !== "string" || typeof v.athleteId !== "string") return null;
  const invite = v.inviteCode.trim();
  const athlete = v.athleteId.trim();
  if (!invite || invite.length > 200 || !UUID.test(athlete)) return null;
  return { inviteCode: invite, athleteId: athlete };
}

/** The headers that say who is asking. */
export function authHeaders(creds: Credentials): Record<string, string> {
  if (isBearer(creds)) return { Authorization: `Bearer ${creds.accessToken}` };
  return { "X-Invite-Code": creds.inviteCode, "X-Athlete-Id": creds.athleteId };
}

function base64UrlJson(part: string): unknown {
  const b64 = part.replace(/-/g, "+").replace(/_/g, "/");
  const padded = b64 + "=".repeat((4 - (b64.length % 4)) % 4);
  const bytes = Uint8Array.from(atob(padded), (c) => c.charCodeAt(0));
  return JSON.parse(new TextDecoder().decode(bytes));
}

/** The account id (`sub`) an access token names, read without verifying it: only to keep one
 * person's cached page apart from another's on this device; the server checks the token. */
export function tokenSubject(token: string): string | null {
  try {
    const claims = base64UrlJson(token.split(".")[1] ?? "") as { sub?: unknown };
    return typeof claims.sub === "string" && claims.sub && claims.sub.length <= 200 ? claims.sub : null;
  } catch {
    return null;
  }
}

/** Who the credentials belong to, for the local cache: the account (`u:<id>`) for a signed-in
 * person, else the athlete id (the key the installed builds' cache already uses); null when
 * neither can be told (no cache then). Never the token itself. */
export function identityOf(creds: Credentials): string | null {
  if (isBearer(creds)) {
    const sub = tokenSubject(creds.accessToken);
    if (sub) return `u:${sub}`;
    return creds.athleteId ?? null;
  }
  return creds.athleteId;
}

/** Read invite credentials from the fragment and strip them from the address bar. Any access
 * token in the fragment is stripped too and never used. */
export function takeHashCredentials(win: Window = window): InviteCredentials | null {
  const hash = win.location.hash.replace(/^#/, "");
  if (!hash) return null;
  const params = new URLSearchParams(hash);
  const hasToken = TOKEN_KEYS.some((k) => params.has(k));
  if (!params.has("invite") && !params.has("athlete") && !hasToken) return null;
  const creds = validCredentials({
    inviteCode: params.get("invite") ?? "",
    athleteId: params.get("athlete") ?? "",
  }) as InviteCredentials | null;
  for (const k of ["invite", "athlete", ...TOKEN_KEYS]) params.delete(k);
  const rest = params.toString();
  const { pathname, search } = win.location;
  win.history.replaceState(win.history.state, "", pathname + search + (rest ? `#${rest}` : ""));
  return creds;
}

function stored(win: Window): Credentials | null {
  try {
    const raw = win.sessionStorage.getItem(STORAGE_KEY);
    return raw ? validCredentials(JSON.parse(raw)) : null;
  } catch {
    return null;
  }
}

export function remember(creds: Credentials, win: Window = window): void {
  try {
    win.sessionStorage.setItem(STORAGE_KEY, JSON.stringify(creds));
  } catch {
    // private mode or storage disabled: the page still works for this load
  }
}

export function forget(win: Window = window): void {
  try {
    win.sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore
  }
}

// What __COACHW_SET_AUTH__ last set, per window. It wins over window.__COACHW_AUTH__, which an
// installed build may inject read-only (writable: false, configurable: false), so assigning to it
// can throw and could never replace it. `creds: null` is an explicit sign-out: the frozen
// injected value is not read again. `seen` is what window.__COACHW_AUTH__ held right after: if
// the app later assigns a new value there itself (the older way to update), that value wins.
const overrides = new WeakMap<Window, { creds: Credentials | null; seen: unknown }>();

/** Resolve credentials (always clears the fragment if it carried them). */
export function readCredentials(win: Window = window): Credentials | null {
  const fromHash = takeHashCredentials(win);
  const override = overrides.get(win);
  if (override && override.seen === win.__COACHW_AUTH__) return override.creds;
  overrides.delete(win);
  const injected = validCredentials(win.__COACHW_AUTH__);
  const creds = injected ?? fromHash ?? stored(win);
  if (creds) remember(creds, win);
  return creds;
}

function mirror(win: Window, value: Window["__COACHW_AUTH__"]): void {
  try {
    win.__COACHW_AUTH__ = value;
  } catch {
    // injected read-only by the app: the override above is what counts
  }
}

/** Replace the credentials at once, without a reload: a refreshed access token, another
 * account, or null to sign out (clears what was kept). Returns false for credentials it cannot
 * use, which leave the current ones in place. */
export function setCredentials(next: unknown, win: Window = window): boolean {
  if (next === null || next === undefined) {
    mirror(win, null);
    overrides.set(win, { creds: null, seen: win.__COACHW_AUTH__ });
    forget(win);
    win.dispatchEvent(new Event(AUTH_EVENT));
    return true;
  }
  const creds = validCredentials(next);
  if (!creds) return false;
  mirror(win, { ...creds });
  overrides.set(win, { creds, seen: win.__COACHW_AUTH__ });
  remember(creds, win);
  win.dispatchEvent(new Event(AUTH_EVENT));
  return true;
}

/** Expose window.__COACHW_SET_AUTH__ for the app. */
export function installAuthBridge(win: Window = window): void {
  win.__COACHW_SET_AUTH__ = (next: unknown) => setCredentials(next, win);
}
