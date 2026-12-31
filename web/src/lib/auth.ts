// Credentials for /app/dashboard (the iOS WebView, P1.3). Never in a query string: query strings
// reach server logs and Referer headers. Sources, first match wins:
//   1. window.__COACHW_AUTH__ = { inviteCode, athleteId }, injected by the app before load
//   2. the URL fragment #invite=…&athlete=… (never sent to a server); removed at once with
//      history.replaceState so it is not left in history or copied with the address
//   3. sessionStorage, so a reload in the same WebView keeps working
// The app may also inject later: set window.__COACHW_AUTH__ and dispatch "coachw:auth".

export interface Credentials {
  inviteCode: string;
  athleteId: string;
}

declare global {
  interface Window {
    __COACHW_AUTH__?: Partial<Credentials> | null;
  }
}

const STORAGE_KEY = "coachw.auth";
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function validCredentials(value: unknown): Credentials | null {
  if (!value || typeof value !== "object") return null;
  const { inviteCode, athleteId } = value as Partial<Credentials>;
  if (typeof inviteCode !== "string" || typeof athleteId !== "string") return null;
  const invite = inviteCode.trim();
  const athlete = athleteId.trim();
  if (!invite || invite.length > 200 || !UUID.test(athlete)) return null;
  return { inviteCode: invite, athleteId: athlete };
}

/** Read credentials from the fragment and strip them from the address bar. */
export function takeHashCredentials(win: Window = window): Credentials | null {
  const hash = win.location.hash.replace(/^#/, "");
  if (!hash) return null;
  const params = new URLSearchParams(hash);
  if (!params.has("invite") && !params.has("athlete")) return null;
  const creds = validCredentials({
    inviteCode: params.get("invite") ?? "",
    athleteId: params.get("athlete") ?? "",
  });
  params.delete("invite");
  params.delete("athlete");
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

/** Resolve credentials once at start-up (always clears the fragment if it carried them). */
export function readCredentials(win: Window = window): Credentials | null {
  const fromHash = takeHashCredentials(win);
  const injected = validCredentials(win.__COACHW_AUTH__);
  const creds = injected ?? fromHash ?? stored(win);
  if (creds) remember(creds, win);
  return creds;
}
