import { useEffect, useMemo, useRef, useState } from "preact/hooks";
import { myDashboard, publicDashboard } from "./lib/api";
import { readCredentials, type Credentials } from "./lib/auth";
import { bootData, dashCache } from "./lib/dashCache";
import { pageOf, yearFromSearch } from "./route";
import { DashboardPage } from "./components/DashboardPage";
import { Notice } from "./components/States";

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
  return <Notice kind="unknown" />;
}

function AppDashboard() {
  const [creds, setCreds] = useState<Credentials | null>(() => readCredentials());
  // the app's injected first-screen data belongs to whoever was signed in when the page opened
  const boot = useRef<{ athleteId: string; data: ReturnType<typeof bootData> } | null>(null);
  if (!boot.current && creds) boot.current = { athleteId: creds.athleteId, data: bootData() };
  const cache = useMemo(() => (creds ? dashCache(creds.athleteId) : undefined), [creds?.athleteId]);

  useEffect(() => {
    // the iOS app may inject credentials after the page loaded
    const onAuth = () => setCreds(readCredentials());
    window.addEventListener("coachw:auth", onAuth);
    return () => window.removeEventListener("coachw:auth", onAuth);
  }, []);

  if (!creds) return <Notice kind="no_credentials" />;
  return (
    <DashboardPage
      key={creds.athleteId}
      mode="app"
      initialYear="all"
      load={(year, signal) => myDashboard(creds, year, signal)}
      cache={cache}
      boot={boot.current?.athleteId === creds.athleteId ? boot.current.data : null}
    />
  );
}
