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
        .onChange(of: accountKey) { old, _ in
            lastAccountKey = lastAccountKey ?? old
        }
        .task(id: accountKey) {
            // the invite code changes with every keystroke in Settings: settle first
            guard let previous = lastAccountKey, previous != accountKey else { return }
            try? await Task.sleep(for: .milliseconds(800))
            guard !Task.isCancelled else { return }
            lastAccountKey = nil
            // another account (or none): its cached dashboard and web data must not linger
            DashboardDataStore.shared.use(settings)
            CoachCatalog.shared.refresh(settings, force: true)
            await WKWebsiteDataStore.default().removeData(
                ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast
            )
        }
    }

    private var accountKey: String {
        "\(settings.siteURL.absoluteString)|\(settings.trimmedInviteCode)"
    }

    private var isWorkingOut: Bool {
        mirror.isActive || mirror.awaitingActivity != nil || mirror.isStartingWatch
    }
}
