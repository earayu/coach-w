import CoachKit
import SwiftUI

struct ContentView: View {
    let mirror: MirrorReceiver
    let voice: VoiceSession
    let recorder: WorkoutRecorder
    let store: WorkoutStore
    @Bindable var settings: AppSettings

    @State private var showSettings = false
    @State private var showCoachPicker = false
    /// Set by the coach picker; Settings opens once the picker is gone (two sheets at once drop one).
    @State private var settingsAfterPicker = false
    /// The one-time permission asks ran: `.task` runs again on every return to this tab.
    @State private var didAskPermissions = false
    /// Today's free voice minutes ran out (429): Pro is offered once, never mid-run (COCH-46).
    @State private var showPaywall = false
    @State private var paywallAfterRun = false
    private let catalog = CoachCatalog.shared

    #if DEBUG
    private var uiPreview: UIPreviewScene? {
        ProcessInfo.processInfo.environment["COACHW_UI_PREVIEW"].flatMap(UIPreviewScene.init(rawValue:))
    }
    #endif

    var body: some View {
        NavigationStack {
            ZStack {
                Theme.canvas.ignoresSafeArea()

                #if DEBUG
                if let preview = uiPreview {
                    previewBody(preview)
                } else {
                    liveBody
                }
                #else
                liveBody
                #endif
            }
            .toolbar(.hidden, for: .navigationBar)
            .sheet(isPresented: $showSettings, onDismiss: { settings.normalize() }) {
                SettingsView(settings: settings)
            }
            .sheet(isPresented: $showPaywall) {
                ProPaywallView(reason: .quotaUsedUp, settings: settings)
            }
            .sheet(isPresented: $showCoachPicker, onDismiss: {
                guard settingsAfterPicker else { return }
                settingsAfterPicker = false
                showSettings = true
            }) {
                CoachPickerSheet(
                    settings: settings,
                    catalog: catalog,
                    isVoiceActive: voice.isActive,
                    onTalkNow: { Task { await voice.start(settings: settings) } },
                    onOpenSettings: { settingsAfterPicker = true }
                )
            }
        }
        .tint(Theme.accent)
        .preferredColorScheme(.dark)
        .onChange(of: voice.quotaExhaustedAt) { _, hit in
            guard hit != nil, !Billing.shared.isPro else { return }
            diag("billing", "voice minutes used up: offering Pro")
            if isWorkoutActive || mirror.isStartingWatch {
                // the watch keeps recording; the offer waits until the run is over
                paywallAfterRun = true
            } else if !showSettings, !showCoachPicker {
                showPaywall = true
            }
        }
        .onChange(of: isWorkoutActive) { _, active in
            guard !active, paywallAfterRun else { return }
            paywallAfterRun = false
            if !Billing.shared.isPro, !showSettings, !showCoachPicker { showPaywall = true }
        }
        .task {
            guard !didAskPermissions else { return }
            didAskPermissions = true
            #if DEBUG
            if let preview = uiPreview {
                if preview == .settings { showSettings = true }
                if preview == .coachPicker { showCoachPicker = true }
                return
            }
            #endif
            if settings.autoConnect, settings.isConfigured { await voice.start(settings: settings) }
            await mirror.requestAuthorization()
            PlaceFinder.shared.requestPermission()
        }
    }

    private var isWorkoutActive: Bool {
        #if DEBUG
        if uiPreview == .active { return true }
        #endif
        return mirror.isActive || mirror.awaitingActivity != nil
    }

    @ViewBuilder
    private var liveBody: some View {
        if isWorkoutActive {
            WorkoutDashboardView(
                activity: mirror.isActive ? mirror.activity ?? .running : mirror.awaitingActivity ?? .running,
                frame: mirror.latest,
                stats: mirror.stats,
                isRunning: mirror.isRunning || !mirror.isActive,
                isFinishing: mirror.state == .stopped,
                voice: VoiceVisualState(voice: voice),
                isConfigured: settings.isConfigured,
                lastError: mirror.lastError ?? (mirror.isActive ? nil : "手表已开始运动，正在接收手表数据，可能要等几十秒。"),
                onPause: { mirror.pause() },
                onResume: { mirror.resume() },
                onEnd: { mirror.end() },
                onConnectVoice: { Task { await voice.start(settings: settings) } },
                onToggleMute: { Task { await voice.toggleMute() } },
                onStopVoice: {
                    diag("phone-ui", "disconnect voice tapped on the dashboard")
                    Task { await voice.stop() }
                },
                onOpenSettings: { showSettings = true }
            )
        } else {
            CoachHomeView(
                voice: VoiceVisualState(voice: voice),
                isConfigured: settings.isConfigured,
                coachName: catalog.name(for: settings),
                coachJoinsWorkouts: settings.wantsCoachForWorkout,
                lastError: mirror.lastError,
                isStartingWatch: mirror.isStartingWatch,
                isWatchSlowToStart: mirror.isWatchSlowToStart,
                onStart: {
                    Task {
                        // the coach talks while the watch wakes up, which can take a while (COCH-17)
                        if settings.wantsCoachForWorkout, !voice.isActive { await voice.start(settings: settings) }
                        await mirror.startOnWatch(.running)
                    }
                },
                onCancelStart: { mirror.cancelStart() },
                onToggleMute: { Task { await voice.toggleMute() } },
                onStopVoice: {
                    diag("phone-ui", "disconnect voice tapped in the lobby")
                    Task { await voice.stop() }
                },
                onChooseCoach: { showCoachPicker = true },
                onOpenSettings: { showSettings = true },
                records: { RecordsView(store: store) }
            )
        }
    }

    #if DEBUG
    @ViewBuilder
    private func previewBody(_ scene: UIPreviewScene) -> some View {
        switch scene {
        case .lobby, .settings, .coachPicker:
            CoachHomeView(
                voice: VoiceVisualState(
                    mode: .idle,
                    isActive: false,
                    isConnected: false,
                    isMuted: false,
                    needsLocalFallback: false
                ),
                isConfigured: true,
                coachName: "林教练",
                lastError: nil,
                onStart: {},
                onToggleMute: {},
                onStopVoice: {},
                onChooseCoach: { showCoachPicker = true },
                onOpenSettings: { showSettings = true },
                records: { RecordsView(records: UIPreviewFixtures.sampleRecords) }
            )

        case .active:
            WorkoutDashboardView(
                activity: .running,
                frame: UIPreviewFixtures.sampleFrame,
                stats: UIPreviewFixtures.sampleStats,
                isRunning: true,
                voice: VoiceVisualState(
                    mode: .speaking,
                    isActive: true,
                    isConnected: true,
                    isMuted: false,
                    needsLocalFallback: false
                ),
                isConfigured: true,
                lastError: nil,
                onPause: {},
                onResume: {},
                onEnd: {},
                onConnectVoice: {},
                onToggleMute: {},
                onStopVoice: {},
                onOpenSettings: { showSettings = true }
            )
        case .records:
            RecordsView(records: UIPreviewFixtures.sampleRecords)
        case .recordDetail:
            RecordDetailView(record: UIPreviewFixtures.sampleRecords[0])
        }
    }
    #endif
}

#if DEBUG
private enum UIPreviewScene: String {
    case lobby
    case active
    case records
    case recordDetail = "record_detail"
    case settings
    case coachPicker = "coach_picker"
}

/// Synthetic fixtures used solely when launching Simulator with `COACHW_UI_PREVIEW` in DEBUG builds.
private enum UIPreviewFixtures {
    /// Received just now, so the preview neither shows a stalled stream nor a runaway clock.
    static let now = Int64(Date().timeIntervalSince1970 * 1000)

    static let sampleFrame = MetricsFrame(
        seq: 1718,
        ts: now,
        activity: "running",
        state: .running,
        elapsedS: 1718,
        phoneTs: now + 68,
        hrBpm: 158,
        distanceM: 5240,
        speedMps: 3.185,
        cadenceSpm: 176,
        powerW: 268,
        strideM: 1.09,
        gctMs: 228,
        voCm: 8.4,
        energyKcal: 362,
        lat: 31.2304,
        lon: 121.4737,
        altM: 42
    )

    static var sampleStats: FrameStats {
        var stats = FrameStats()
        for i in 1...12 {
            let ts: Int64 = now - 12_000 + Int64(i) * 1000
            stats.record(
                MetricsFrame(
                    seq: i,
                    ts: ts,
                    activity: "running",
                    state: .running,
                    elapsedS: Double(i),
                    phoneTs: ts + 68
                )
            )
        }
        return stats
    }

    static let sampleRecords: [WorkoutRecord] = [
        WorkoutRecord(
            activity: "running",
            startedAt: Date().addingTimeInterval(-3600),
            endedAt: Date().addingTimeInterval(-1882),
            durationS: 1718,
            distanceM: 5240,
            energyKcal: 362,
            avgHrBpm: 154,
            maxHrBpm: 169,
            avgSpeedMps: 3.05,
            avgCadenceSpm: 176,
            avgPowerW: 264,
            kmSplitsS: [338, 326, 321, 314, 319],
            lines: [
                CoachLine(at: Date().addingTimeInterval(-3540), text: "出发啦！前五分钟先轻松热身，把步频慢慢带起来。", source: .coach),
                CoachLine(at: Date().addingTimeInterval(-2600), text: "第 3 公里用时 5 分 21 秒，心率稳在有氧区，节奏非常顺。", source: .coach),
                CoachLine(at: Date().addingTimeInterval(-2280), text: "第 4 公里 5 分 14 秒，是今天最快的一公里，注意保持放松摆臂。", source: .coach),
                CoachLine(at: Date().addingTimeInterval(-1880), text: "辛苦了！今天共跑 5.24 公里，用时 28 分 38 秒，平均心率 154，第 4 公里最快。", source: .coach),
            ]
        ),
        WorkoutRecord(
            activity: "running",
            startedAt: Date().addingTimeInterval(-90_000),
            endedAt: Date().addingTimeInterval(-86_400),
            durationS: 3600,
            distanceM: 10_120,
            energyKcal: 640,
            avgHrBpm: 148,
            maxHrBpm: 163,
            avgSpeedMps: 2.81,
            avgCadenceSpm: 172,
            avgPowerW: 241,
            kmSplitsS: [362, 358, 357, 355, 356, 354, 357, 355, 352, 349],
            lines: [
                CoachLine(at: Date().addingTimeInterval(-88_200), text: "第 5 公里用时 5 分 56 秒，节奏很稳，后半程保持这个呼吸。", source: .coach),
            ]
        ),
    ]
}
#endif
