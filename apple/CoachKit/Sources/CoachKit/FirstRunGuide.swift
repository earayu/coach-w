import Foundation

/// The first ten seconds after a brand-new sign-in (COCH-50): one screen that connects Apple
/// Health, shows the runs coming in, and lands on a filled 「数据」 tab.
///
/// Returning runners never see it, and never wait for it: a finished or skipped guide, sync
/// already on, or any run already on this phone decides it on the spot, before HealthKit is
/// asked anything. Only someone with none of those waits the few milliseconds HealthKit takes to
/// say whether its access sheet would still appear; the guide shows only when it would.
///
/// Pure state: the app runs the effects (HealthKit, the sync, `UserDefaults`, the tab switch).
public struct FirstRunGuide: Equatable, Sendable {
    /// Where `isCompleted` is kept between launches.
    public static let defaultsKey = "first_run_guide_completed"
    /// How long the 「点亮了 N 次跑步」 beat stays before the dashboard takes over.
    public static let celebration: Duration = .milliseconds(1200)

    public enum Phase: Equatable, Sendable {
        /// Nobody signed in: the welcome screen is up.
        case signedOut
        /// Signed in, no local runs: waiting for HealthKit to say whether it would still ask.
        case checking
        /// Not shown: a returning runner, or the guide is done.
        case hidden
        /// The connect screen: 「开启 Apple 健康同步」 or 「先逛逛」.
        case prompt
        /// Access asked, nothing read yet.
        case connecting
        /// Runs coming in.
        case syncing(Progress)
        /// Done: how many runs this phone has delivered, shown for a moment.
        case celebrating(runs: Int)
    }

    public struct Progress: Equatable, Sendable {
        public enum Stage: Equatable, Sendable { case reading, uploading }
        public let stage: Stage
        public let done: Int
        public let total: Int

        public init(stage: Stage, done: Int, total: Int) {
            self.stage = stage
            self.done = done
            self.total = total
        }

        public var fraction: Double { total > 0 ? min(1, Double(done) / Double(total)) : 0 }
    }

    /// What is known about this phone without asking HealthKit.
    public struct Facts: Equatable, Sendable {
        public var isSignedIn: Bool
        /// Runs already on this phone: synced before, or recorded with the coach.
        public var hasLocalRuns: Bool
        /// Running sync already on: this runner connected Health before.
        public var syncEnabled: Bool

        public init(isSignedIn: Bool, hasLocalRuns: Bool, syncEnabled: Bool) {
            self.isSignedIn = isSignedIn
            self.hasLocalRuns = hasLocalRuns
            self.syncEnabled = syncEnabled
        }
    }

    public enum Event: Equatable, Sendable {
        /// At launch and whenever the account changes.
        case account(Facts)
        /// HealthKit's answer: whether its access sheet would still appear.
        case healthAccess(needsRequest: Bool)
        case connectTapped
        case progress(Progress)
        /// The import ended; `runs` is how many this phone has delivered in all.
        case syncFinished(runs: Int)
        /// The import stopped on an error; the 「数据」 tab's card offers to try again.
        case syncFailed
        /// 「先逛逛」.
        case skipped
        case celebrationEnded
    }

    public enum Effect: Equatable, Sendable {
        case checkHealthAccess
        /// Ask for access, then import every run and keep syncing new ones.
        case connectHealth
        /// Remember for good that the guide is done.
        case markCompleted
        /// Bring the 「数据」 tab forward and refresh it.
        case showDataTab
        /// Send `.celebrationEnded` after `celebration`.
        case endCelebrationLater
    }

    public private(set) var phase: Phase = .signedOut
    public private(set) var isCompleted: Bool

    public init(isCompleted: Bool) {
        self.isCompleted = isCompleted
    }

    /// The guide covers the app (the checking phase too, so a new runner never sees the empty
    /// dashboard flash by first).
    public var isPresented: Bool {
        switch phase {
        case .signedOut, .hidden: false
        case .checking, .prompt, .connecting, .syncing, .celebrating: true
        }
    }

    @discardableResult
    public mutating func handle(_ event: Event) -> [Effect] {
        switch event {
        case .account(let facts):
            guard facts.isSignedIn else {
                phase = .signedOut
                return []
            }
            // an import already under way keeps going for the same sign-in
            if isBusy { return [] }
            if isCompleted || facts.hasLocalRuns || facts.syncEnabled {
                phase = .hidden
                return []
            }
            phase = .checking
            return [.checkHealthAccess]

        case .healthAccess(let needsRequest):
            // late answer: signed out, or decided some other way meanwhile
            guard phase == .checking else { return [] }
            phase = needsRequest ? .prompt : .hidden
            return []

        case .connectTapped:
            guard phase == .prompt else { return [] }
            phase = .connecting
            return [.connectHealth]

        case .progress(let progress):
            switch phase {
            case .connecting, .syncing: phase = .syncing(progress)
            default: break
            }
            return []

        case .syncFinished(let runs):
            guard isBusy else { return finishQuietly() }
            isCompleted = true
            phase = .celebrating(runs: runs)
            return [.markCompleted, .showDataTab, .endCelebrationLater]

        case .syncFailed:
            guard isBusy else { return finishQuietly() }
            isCompleted = true
            phase = .hidden
            return [.markCompleted, .showDataTab]

        case .skipped:
            switch phase {
            case .prompt, .connecting, .syncing:
                // an import already started keeps going; the 「数据」 tab shows its progress
                isCompleted = true
                phase = .hidden
                return [.markCompleted, .showDataTab]
            default:
                return []
            }

        case .celebrationEnded:
            guard case .celebrating = phase else { return [] }
            phase = .hidden
            return []
        }
    }

    /// Connecting or importing right now.
    private var isBusy: Bool {
        switch phase {
        case .connecting, .syncing: true
        default: false
        }
    }

    /// An import that ends after 「先逛逛」 or a sign-out changes nothing on screen.
    private func finishQuietly() -> [Effect] { [] }
}

/// The guide's words, kept here so they are checked with the rest of the release copy.
public enum FirstRunCopy {
    public static let title = "连接 Apple 健康"
    public static let headline = "10 秒点亮你的跑步地图"
    public static let detail = "只读取 Apple 健康里的跑步记录。地图上每条轨迹的起点和终点附近 200 米默认自动隐藏，保护你的住址隐私。"
    public static let connect = "开启 Apple 健康同步"
    public static let skip = "先逛逛"
    public static let connecting = "正在连接 Apple 健康…"

    public static func progress(_ progress: FirstRunGuide.Progress) -> String {
        switch progress.stage {
        case .reading: "已发现 \(progress.total) 次跑步，正在点亮你的轨迹…"
        case .uploading: "已同步 \(progress.done) 次跑步…"
        }
    }

    public static func celebration(runs: Int) -> String {
        runs > 0 ? "点亮了 \(runs) 次跑步" : "准备好了，跑完第一次就会出现在这里"
    }
}
