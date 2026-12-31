import CoachKit
import SwiftUI
import UIKit
import WebKit

/// How the embedded dashboard is doing, for the native overlay on top of it.
enum DashboardLoadState: Equatable {
    case loading
    case loaded
    /// Plain words for the retry card.
    case failed(String)
}

/// The web dashboard (`/app/dashboard`, COCH-27) inside the 「数据」 tab.
///
/// Sign-in goes in through a document-start user script (`DashboardBridge.authScript`), never the
/// URL: `{ accessToken, athleteId }` when signed in with Apple, `{ inviteCode, athleteId }` for an
/// athlete who has not yet (COCH-41). A refreshed token reaches the open page through
/// `window.__COACHW_SET_AUTH__` without a reload; so does the cached dashboard (`DashboardBridge.bootDataScript`, COCH-35), which lets the
/// page draw before the network answers. The view lives as long as the tab: switching tabs
/// never rebuilds or reloads it, and newer data reaches the open page without a reload. The page shares posters and links through the `coachwShare` message handler; downloads
/// and `data:` images go to the share sheet too. Only the dashboard's own origin loads inside;
/// links elsewhere open in Safari.
struct DashboardWebView: UIViewRepresentable {
    let site: URL
    let credentials: AuthCredentials
    /// Changing it reloads the page, e.g. after new runs were synced or on 「重试」. Once the page
    /// has shown, a reload keeps it on screen instead of going back to the spinner.
    let reloadKey: Int
    /// The scripts carrying the cached dashboard (`window.__COACHW_BOOT_DATA__`), prepared off
    /// the main thread, and their version. Installing them here is plain string work.
    let boot: DashboardBridge.PreparedBootData?
    let bootGeneration: Int
    let onState: @MainActor (DashboardLoadState) -> Void
    let onShare: @MainActor (ShareItem) -> Void

    func makeCoordinator() -> Coordinator {
        Coordinator(origin: CoachSite.root(site), onState: onState, onShare: onShare)
    }

    /// The document-start scripts: sign-in, share fallback, and the cached data when there is some.
    private func installScripts(_ content: WKUserContentController) {
        content.removeAllUserScripts()
        if let auth = DashboardBridge.authScript(credentials: credentials, origin: site) {
            content.addUserScript(WKUserScript(source: auth, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
        content.addUserScript(WKUserScript(
            source: DashboardBridge.shareFallbackScript, injectionTime: .atDocumentStart, forMainFrameOnly: true
        ))
        content.addUserScript(WKUserScript(
            source: DashboardBridge.appFeelScript, injectionTime: .atDocumentStart, forMainFrameOnly: true
        ))
        if let boot {
            content.addUserScript(WKUserScript(source: boot.bootScript, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        }
    }

    func makeUIView(context: Context) -> WKWebView {
        let content = WKUserContentController()
        installScripts(content)
        // the content controller holds its handlers strongly: go through a weak hop
        content.add(WeakMessageHandler(context.coordinator), name: DashboardBridge.shareHandlerName)

        let configuration = WKWebViewConfiguration()
        configuration.userContentController = content
        // persistent, so the page's scripts and styles come from the disk cache on the next
        // launch instead of a round trip to Hong Kong (COCH-35); sign-in is injected each time and
        // the page clears it after reading, and an account change wipes this store
        configuration.websiteDataStore = .default()
        configuration.allowsInlineMediaPlayback = true

        let webView = WKWebView(frame: .zero, configuration: configuration)
        webView.navigationDelegate = context.coordinator
        webView.uiDelegate = context.coordinator
        webView.isOpaque = false
        webView.backgroundColor = .black
        webView.scrollView.backgroundColor = .black
        webView.scrollView.contentInsetAdjustmentBehavior = .automatic
        webView.allowsBackForwardNavigationGestures = false
        // an app screen, not a web page: no link previews, no pinch or bounce zoom (COCH-35)
        webView.allowsLinkPreview = false
        webView.scrollView.delegate = context.coordinator
        Coordinator.lockZoom(webView.scrollView)
        #if DEBUG
        webView.isInspectable = true
        #endif

        let refresh = UIRefreshControl()
        refresh.tintColor = .white
        refresh.addTarget(context.coordinator, action: #selector(Coordinator.pullToRefresh(_:)), for: .valueChanged)
        webView.scrollView.refreshControl = refresh

        context.coordinator.webView = webView
        context.coordinator.lastReloadKey = reloadKey
        context.coordinator.lastBootGeneration = bootGeneration
        context.coordinator.lastCredentials = credentials
        context.coordinator.load(CoachSite.dashboard(base: site))
        return webView
    }

    func updateUIView(_ webView: WKWebView, context: Context) {
        let coordinator = context.coordinator
        coordinator.onState = onState
        coordinator.onShare = onShare
        if coordinator.lastCredentials != credentials {
            // a refreshed token for the same account (another account rebuilds the whole view):
            // later loads get it at document start, the open page through its hook
            coordinator.lastCredentials = credentials
            installScripts(webView.configuration.userContentController)
            // a page still loading may have run its document-start scripts with the old token and
            // has no hook yet: the new one waits for `didFinish`
            if case .bearer(let token, let athlete) = credentials,
               let script = coordinator.authDelivery.update(
                   DashboardBridge.setAuthScript(accessToken: token, athleteID: athlete, origin: site)
               ) {
                webView.evaluateJavaScript(script, completionHandler: nil)
            }
        }
        if coordinator.lastBootGeneration != bootGeneration {
            coordinator.lastBootGeneration = bootGeneration
            // later loads boot with the new data; the open page gets it straight away, a page
            // still loading gets it when the load finishes
            installScripts(webView.configuration.userContentController)
            if let boot, let script = coordinator.delivery.update(boot.updateScript) {
                webView.evaluateJavaScript(script, completionHandler: nil)
            }
        }
        guard coordinator.lastReloadKey != reloadKey else { return }
        coordinator.lastReloadKey = reloadKey
        coordinator.load(CoachSite.dashboard(base: site))
    }

    static func dismantleUIView(_ webView: WKWebView, coordinator: Coordinator) {
        webView.configuration.userContentController.removeScriptMessageHandler(forName: DashboardBridge.shareHandlerName)
        webView.stopLoading()
    }

    @MainActor
    final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler, WKDownloadDelegate,
        UIScrollViewDelegate {
        let origin: URL
        var onState: @MainActor (DashboardLoadState) -> Void
        var onShare: @MainActor (ShareItem) -> Void
        weak var webView: WKWebView?
        var lastReloadKey = 0
        var lastBootGeneration = 0
        var lastCredentials: AuthCredentials = .none
        /// Whether the page has finished loading once (later reloads happen behind it), and the
        /// fresher data waiting for that.
        var delivery = BootDataDelivery()
        /// The same for a refreshed sign-in: its `pending` is the auth script waiting for the load.
        var authDelivery = BootDataDelivery()
        var hasShown: Bool { delivery.hasShown }
        private var downloads: [ObjectIdentifier: URL] = [:]

        init(origin: URL, onState: @escaping @MainActor (DashboardLoadState) -> Void, onShare: @escaping @MainActor (ShareItem) -> Void) {
            self.origin = origin
            self.onState = onState
            self.onShare = onShare
        }

        /// The last state reported, so a cancelled navigation never overwrites a real outcome.
        private var state: DashboardLoadState = .loading

        private func report(_ new: DashboardLoadState) {
            // a quiet reload that fails keeps the page that is already showing
            if hasShown, case .failed = new, webView?.url != nil {
                diag("dashboard", "background reload failed, keeping the page")
                state = .loaded
                onState(.loaded)
                return
            }
            state = new
            onState(new)
        }

        func load(_ url: URL) {
            if !hasShown {
                // called from SwiftUI's view update: report on the next turn, not during it
                state = .loading
                Task { @MainActor [weak self] in self?.onState(.loading) }
            }
            webView?.load(URLRequest(url: url, cachePolicy: .reloadRevalidatingCacheData, timeoutInterval: 20))
        }

        @objc func pullToRefresh(_ control: UIRefreshControl) {
            webView?.reload()
            control.endRefreshing()
        }

        private func isOwnOrigin(_ url: URL?) -> Bool {
            guard let url else { return false }
            return CoachSite.root(url) == origin
        }

        // MARK: Bridge

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            // only the dashboard itself may ask, not an embedded frame from elsewhere
            guard message.frameInfo.isMainFrame, isOwnOrigin(message.frameInfo.request.url) else {
                diag("dashboard", "share request from another origin ignored")
                return
            }
            do {
                let payload = try SharePayload.parse(message.body)
                if let item = ShareItem(payload) { onShare(item) }
            } catch {
                diag("dashboard", "share request refused: \(error)")
            }
        }

        // MARK: Navigation

        func webView(
            _ webView: WKWebView, decidePolicyFor action: WKNavigationAction
        ) async -> WKNavigationActionPolicy {
            guard let url = action.request.url else { return .cancel }
            if action.shouldPerformDownload { return .download }
            if url.scheme?.lowercased() == "data" {
                // a poster opened or downloaded as a data: link
                if let data = try? SharePayload.pngData(fromDataURL: url.absoluteString), let item = ShareItem(.png(data)) {
                    onShare(item)
                }
                return .cancel
            }
            if url.scheme == "about" || url.scheme == "blob" { return .allow }
            let isMainFrame = action.targetFrame?.isMainFrame ?? true
            if !isMainFrame { return .allow }
            if isOwnOrigin(url) { return .allow }
            // anything else leaves the app's dashboard: open it in Safari when the person tapped it
            if action.navigationType == .linkActivated, ["http", "https"].contains(url.scheme?.lowercased() ?? "") {
                await UIApplication.shared.open(url)
            }
            return .cancel
        }

        func webView(
            _ webView: WKWebView, decidePolicyFor response: WKNavigationResponse
        ) async -> WKNavigationResponsePolicy {
            if !response.canShowMIMEType { return .download }
            if response.isForMainFrame, let http = response.response as? HTTPURLResponse, http.statusCode >= 400 {
                diag("dashboard", "dashboard answered \(http.statusCode)")
                report(.failed(http.statusCode == 404 ? "数据主页还在准备中，稍后再来看看" : "数据主页暂时打不开"))
                return .cancel
            }
            return .allow
        }

        // MARK: Zoom lock

        /// WebKit resets the zoom limits from the page's viewport on every load, so this runs
        /// again after each navigation and whenever a zoom tries to start.
        static func lockZoom(_ scrollView: UIScrollView) {
            scrollView.minimumZoomScale = 1.0
            scrollView.maximumZoomScale = 1.0
            scrollView.bouncesZoom = false
            scrollView.pinchGestureRecognizer?.isEnabled = false
            if scrollView.zoomScale != 1.0 { scrollView.setZoomScale(1.0, animated: false) }
        }

        func viewForZooming(in scrollView: UIScrollView) -> UIView? { nil }

        func scrollViewWillBeginZooming(_ scrollView: UIScrollView, with view: UIView?) {
            Self.lockZoom(scrollView)
        }

        func scrollViewDidZoom(_ scrollView: UIScrollView) {
            if scrollView.zoomScale != 1.0 { Self.lockZoom(scrollView) }
        }

        func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
            Self.lockZoom(webView.scrollView)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            Self.lockZoom(webView.scrollView)
            if let auth = authDelivery.pageLoaded() {
                webView.evaluateJavaScript(auth, completionHandler: nil)
            }
            if let waiting = delivery.pageLoaded() {
                webView.evaluateJavaScript(waiting, completionHandler: nil)
            }
            report(.loaded)
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            fail(error)
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            fail(error)
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            diag("dashboard", "web content process ended, reloading")
            webView.reload()
        }

        private func fail(_ error: Error) {
            let ns = error as NSError
            // cancelled loads (a reload, or a response we turned into a download) are not failures
            if ns.domain == NSURLErrorDomain, ns.code == NSURLErrorCancelled { return }
            // WebKitErrorFrameLoadInterruptedByPolicyChange: our own policy cancelled the load (the
            // 404 card above, or a response turned into a download). It lives in
            // "WebKitErrorDomain", not WKError.errorDomain ("WKErrorDomain", codes 1...16).
            if ns.domain == "WebKitErrorDomain" || ns.domain == WKError.errorDomain, ns.code == 102 { return }
            diag("dashboard", "load failed: \(ns.domain) \(ns.code)")
            // a late failure must not replace a 404 card already shown
            if case .failed = state { return }
            let offline = ns.domain == NSURLErrorDomain && [NSURLErrorNotConnectedToInternet, NSURLErrorNetworkConnectionLost, NSURLErrorTimedOut].contains(ns.code)
            report(.failed(offline ? "网络好像不太通，连上后再试" : "数据主页暂时打不开"))
        }

        func webView(
            _ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload
        ) {
            download.delegate = self
        }

        func webView(
            _ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload
        ) {
            download.delegate = self
        }

        // MARK: Windows

        /// `target="_blank"`: the dashboard's own pages load here, everything else in Safari.
        func webView(
            _ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
            for action: WKNavigationAction, windowFeatures: WKWindowFeatures
        ) -> WKWebView? {
            if let url = action.request.url {
                if isOwnOrigin(url) {
                    webView.load(action.request)
                } else if ["http", "https"].contains(url.scheme?.lowercased() ?? "") {
                    UIApplication.shared.open(url)
                }
            }
            return nil
        }

        // MARK: Downloads

        func download(
            _ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String
        ) async -> URL? {
            let folder = FileManager.default.temporaryDirectory.appending(path: "dashboard-share", directoryHint: .isDirectory)
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let name = (suggestedFilename as NSString).lastPathComponent
            let url = folder.appending(path: name.isEmpty ? "coach-w.png" : name)
            try? FileManager.default.removeItem(at: url)
            downloads[ObjectIdentifier(download)] = url
            return url
        }

        func downloadDidFinish(_ download: WKDownload) {
            guard let url = downloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
            if let data = try? Data(contentsOf: url), let image = UIImage(data: data) {
                onShare(ShareItem(image: image))
            } else {
                onShare(ShareItem(url: url))
            }
        }

        func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
            downloads.removeValue(forKey: ObjectIdentifier(download))
            diag("dashboard", "download failed: \((error as NSError).code)")
        }
    }
}

/// Forwards script messages without the content controller keeping the coordinator alive.
@MainActor
private final class WeakMessageHandler: NSObject, WKScriptMessageHandler {
    weak var target: WKScriptMessageHandler?

    init(_ target: WKScriptMessageHandler) { self.target = target }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        target?.userContentController(controller, didReceive: message)
    }
}
