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
    /// The first ten seconds after a brand-new sign-in (COCH-50).
    @State private var guide = FirstRunGuide()
    /// The guide's HealthKit, cache, import and timer work, cancelled on every account change.
    @State private var guideTasks: [Task<Void, Never>] = []
    private let runningPage = RunningPageSync.shared

    var body: some View {
        Group {
            if showsWelcome {
                // nobody to speak for yet: Sign in with Apple first (COCH-41)
                WelcomeView(settings: settings)
                    .transition(.opacity)
            } else {
                // the tabs stay underneath the guide, so the dashboard is warm when it lifts
                tabs
                    .overlay {
                        if let phase = guidePhaseOnScreen {
                            HealthOnboardingView(phase: phase) {
                                diag("phone-ui", "first-run connect health tapped")
                                send(.connectTapped)
                            } onSkip: {
                                diag("phone-ui", "first-run guide skipped")
                                send(.skipped)
                            }
                            .transition(.opacity)
                        }
                    }
                    .animation(.easeInOut(duration: 0.4), value: showsGuide)
            }
        }
        .animation(.easeInOut(duration: 0.3), value: showsWelcome)
        // decided at once for a returning runner: no wait, no flash (COCH-50)
        .onAppear { guideAccountChanged() }
        .onChange(of: guideAccountKey) { _, _ in guideAccountChanged() }
        .onChange(of: runningPage.guideProgress) { _, progress in
            if let progress { send(.progress(progress)) }
        }
        .onChange(of: accountKey) { old, _ in
            lastAccountKey = lastAccountKey ?? old
            // another account (or none): the voice session belonged to the old one (COCH-54)
            if voice.isActive {
                diag("voice", "account changed during a voice session: stopping the coach")
                Task { await voice.stop(discardOfflineSpeech: true) }
            }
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
        if ProcessInfo.processInfo.environment["COACHW_FIRST_RUN_PREVIEW"] != nil { return false }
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

    // MARK: First-run guide

    /// Never over a workout in progress: the coach tab comes first.
    private var showsGuide: Bool { guidePhaseOnScreen != nil }

    private var guidePhaseOnScreen: FirstRunGuide.Phase? {
        #if DEBUG
        // `COACHW_FIRST_RUN_PREVIEW=prompt|syncing|empty`: the guide's screens, for layout checks
        // (e.g. iPhone SE at the largest text size) without a fresh HealthKit state
        switch ProcessInfo.processInfo.environment["COACHW_FIRST_RUN_PREVIEW"] {
        case "prompt": return .prompt
        case "syncing": return .syncing(.init(stage: .uploading, done: 42, total: 120))
        case "empty": return .noRunsYet
        default: break
        }
        #endif
        return guide.isPresented && !isWorkingOut ? guide.phase : nil
    }

    /// The account the guide is for; nil while nobody is signed in.
    private var guideAccountKey: String? { settings.isConfigured ? accountKey : nil }

    /// What decides the guide without asking HealthKit or the disk: this account finished it
    /// before, any run already on this phone, or sync already on, means a returning runner.
    private var guideFacts: FirstRunGuide.Facts {
        let key = guideAccountKey
        return FirstRunGuide.Facts(
            accountKey: key,
            isCompleted: key.map(FirstRunRecord.isCompleted) ?? false,
            hasLocalRuns: runningPage.syncedCount > 0 || !store.records.isEmpty,
            syncEnabled: runningPage.isEnabled
        )
    }

    /// Another account, or none: whatever the guide was doing for the previous one stops, and
    /// its late answers are dropped by the generation they carry.
    private func guideAccountChanged() {
        if guide.accountKey != guideAccountKey {
            guideTasks.forEach { $0.cancel() }
            guideTasks.removeAll()
        }
        send(.account(guideFacts))
    }

    private func send(_ event: FirstRunGuide.Event, generation: Int? = nil) {
        let effects = guide.handle(event, generation: generation)
        let gen = guide.generation
        for effect in effects {
            switch effect {
            case .checkHealthAccess:
                guideTask {
                    let needed = await runningPage.healthAccessNeeded()
                    send(.healthAccess(needsRequest: needed), generation: gen)
                }
            case .checkCachedDashboard:
                guideTask {
                    let hasRuns = await DashboardDataStore.shared.cachedDashboardHasRuns(for: settings)
                    send(.cachedDashboard(hasRuns: hasRuns), generation: gen)
                }
            case .connectHealth:
                // not cancelled with the rest: RunningPageSync stops an import for a gone account
                // itself, and cancelling would only turn a healthy import into an error; the
                // generation drops a result that arrives for another account
                Task {
                    let result = await runningPage.connectHealth()
                    send(.importFinished(result), generation: gen)
                }
            case .markCompleted(let key):
                FirstRunRecord.mark(key)
                diag("phone-ui", "first-run guide completed")
            case .showDataTab:
                DashboardDataStore.shared.refresh(settings, force: true)
                // a run that started meanwhile keeps the coach tab
                if !isWorkingOut { tab = .data }
            case .endClosingBeatLater:
                guideTask {
                    try? await Task.sleep(for: FirstRunGuide.closingBeat)
                    send(.closingBeatEnded, generation: gen)
                }
            }
        }
    }

    private func guideTask(_ work: @escaping @MainActor () async -> Void) {
        guideTasks.append(Task { await work() })
    }

    /// Site and account, never the token: a refresh is not another account.
    private var accountKey: String { settings.accountKey }

    private var isWorkingOut: Bool {
        mirror.isActive || mirror.awaitingActivity != nil || mirror.isStartingWatch
    }
}
