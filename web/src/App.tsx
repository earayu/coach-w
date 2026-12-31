import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { myDashboard, publicDashboard } from "./lib/api";
import { AUTH_EVENT, identityOf, readCredentials, type Credentials } from "./lib/auth";
import { bootData, clearDashCache, dashCache } from "./lib/dashCache";
import { pageOf, yearFromSearch } from "./route";
import { DashboardPage } from "./components/DashboardPage";
import { Notice } from "./components/States";
import { PrivacyPage } from "./components/PrivacyPage";

export function App() {
  const page = pageOf(window.location.pathname);

  if (page.kind === "public") {
    if (!page.handle) return <Notice kind="not_found" />;
    const handle = page.handle;
    return (
      <DashboardPage
        key={handle}
        mode="public"
        initialYear={yearFromSearch(window.location.search)}
        load={(year, signal) => publicDashboard(handle, year, signal)}
        shareUrl={`${window.location.origin}/u/${handle}`}
      />
    );
  }
  if (page.kind === "app") return <AppDashboard />;
  if (page.kind === "privacy") return <PrivacyPage />;
  return <Notice kind="unknown" />;
}

function AppDashboard() {
  const [creds, setCreds] = useState<Credentials | null>(() => readCredentials());
  // requests read the newest credentials: a refreshed access token takes effect at once, without
  // remounting the page or refetching what is on screen
  const latest = useRef(creds);
  latest.current = creds;
  const who = creds ? identityOf(creds) : null;
  // the app's injected first-screen data belongs to whoever was signed in when the page opened
  const boot = useRef<{ who: string | null; data: ReturnType<typeof bootData> } | null>(null);
  if (!boot.current && creds) boot.current = { who, data: bootData() };
  const cache = useMemo(() => (who ? dashCache(who) : undefined), [who]);

  useEffect(() => {
    // the iOS app may inject or replace credentials after the page loaded (__COACHW_SET_AUTH__)
    const onAuth = () => {
      const next = readCredentials();
      if (!next) clearDashCache();
      setCreds(next);
    };
    window.addEventListener(AUTH_EVENT, onAuth);
    return () => window.removeEventListener(AUTH_EVENT, onAuth);
  }, []);

  if (!creds) return <Notice kind="no_credentials" />;
  return (
    <DashboardPage
      key={who ?? "anonymous"}
      mode="app"
      initialYear="all"
      load={(year, signal) => myDashboard(latest.current ?? creds, year, signal)}
      cache={cache}
      boot={boot.current && boot.current.who === who ? boot.current.data : null}
    />
  );
}
