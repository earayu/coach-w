import CoachKit
import SwiftUI
import WebKit

/// Two tabs (COCH-29): 「数据」, the home most people come for, and 「AI 教练」 for running with the
/// voice coach. A workout in progress always brings the coach tab forward.
///
/// Both tabs stay alive for the life of the app (COCH-35): switching only changes which one is on
/// screen, so the dashboard's web view is never rebuilt or reloaded by a tab switch.
struct RootTabView: View {
    let mirror: MirrorReceiver
    let voice: VoiceSession
    let recorder: WorkoutRecorder
    let store: WorkoutStore
    @Bindable var settings: AppSettings

    enum Tab: Hashable {
        case data
        case coach
    }

    @State private var tab: Tab = .data
    /// The account before an edit in Settings started, until the change settles.
    @State private var lastAccountKey: String?

    var body: some View {
        Group {
            if showsWelcome {
                // nobody to speak for yet: Sign in with Apple first (COCH-41)
                WelcomeView(settings: settings)
                    .transition(.opacity)
            } else {
                tabs
            }
        }
        .animation(.easeInOut(duration: 0.3), value: showsWelcome)
        .onChange(of: accountKey) { old, _ in
            lastAccountKey = lastAccountKey ?? old
        }
        .task(id: accountKey) {
            // the debug invite code changes with every keystroke in Settings: settle first
            guard let previous = lastAccountKey else { return }
            try? await Task.sleep(for: .milliseconds(800))
            guard !Task.isCancelled else { return }
            if previous != accountKey {
                // another account (or none): its web data goes first, then the store switches to
                // the new account; until it has, the 「数据」 tab shows no page at all
                await WKWebsiteDataStore.default().removeData(
                    ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast
                )
                // cancelled meanwhile: the next change picks this one up, `lastAccountKey` is kept
                guard !Task.isCancelled else { return }
                CoachCatalog.shared.refresh(settings, force: true)
                Billing.shared.accountChanged()
            }
            DashboardDataStore.shared.use(settings)
            lastAccountKey = nil
        }
    }

    /// Signed out and no invite code: the welcome screen. A workout already running keeps the
    /// coach tab, so nobody is cut off mid-run.
    private var showsWelcome: Bool {
        #if DEBUG
        if ProcessInfo.processInfo.environment["COACHW_UI_PREVIEW"] != nil { return false }
        #endif
        return !settings.isConfigured && !isWorkingOut
    }

    private var tabs: some View {
        TabView(selection: $tab) {
            DataHomeView(settings: settings, runningPage: .shared)
                .tabItem { Label("数据", systemImage: "chart.bar.xaxis") }
                .tag(Tab.data)
            ContentView(mirror: mirror, voice: voice, recorder: recorder, store: store, settings: settings)
                .tabItem { Label("AI 教练", systemImage: "figure.run") }
                .tag(Tab.coach)
        }
        .tint(Theme.accent)
        .preferredColorScheme(.dark)
        .onAppear {
            #if DEBUG
            // `COACHW_UI_PREVIEW` scenes are coach-tab screens
            if ProcessInfo.processInfo.environment["COACHW_UI_PREVIEW"] != nil { tab = .coach }
            #endif
            if isWorkingOut { tab = .coach }
        }
        .onChange(of: isWorkingOut) { _, working in
            if working { tab = .coach }
        }
    }

    /// Site and account, never the token: a refresh is not another account.
    private var accountKey: String { settings.accountKey }

    private var isWorkingOut: Bool {
        mirror.isActive || mirror.awaitingActivity != nil || mirror.isStartingWatch
    }
}
