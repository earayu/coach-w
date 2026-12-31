// Inside the Coach W app (/app/dashboard in a WKWebView) the page should feel native (COCH-34):
// no pinch zoom, no double-tap zoom, no text selection or callouts. Only vertical scrolling, the
// poster gallery's horizontal swipe and the map's own gestures stay. The public page /u/* keeps
// normal browser behaviour except the viewport scale lock in index.html.

export function isAppPath(pathname: string): boolean {
  return /^\/app(\/|$)/.test(pathname);
}

/** Mark the page as in-app and block the iOS page-zoom gestures; returns an undo for tests. */
export function lockAppGestures(doc: Document = document): () => void {
  doc.documentElement.classList.add("in-app");
  // Safari's proprietary pinch events: cancelling them stops page zoom even if a WebView ignores
  // user-scalable=no (touch-action in styles.css covers double-tap)
  const block = (e: Event) => e.preventDefault();
  const events = ["gesturestart", "gesturechange", "gestureend"];
  for (const name of events) doc.addEventListener(name, block, { passive: false });
  return () => {
    doc.documentElement.classList.remove("in-app");
    for (const name of events) doc.removeEventListener(name, block);
  };
}
