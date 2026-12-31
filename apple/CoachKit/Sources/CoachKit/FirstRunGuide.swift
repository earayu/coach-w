import CryptoKit
import Foundation

/// How one Apple Health import ended, as the caller that started it sees it (COCH-50). Never
/// read off shared state: `lastError` belongs to whichever sync ran last.
public enum HealthImportResult: Equatable, Sendable {
    /// Health gave `runs` runs and every one of them reached the server.
    case imported(runs: Int)
    /// Health gave no runs: none recorded yet, or reading was not allowed (HealthKit does not
    /// say which). History stays unimported, so the next sync tries everything again.
    case empty
    case failed
    /// Another sync was already running, or the phone locked mid-way; it carries on by itself.
    case busy
    /// Signed out, or another account, mid-way: the result belongs to nobody.
    case cancelled
}

/// The first ten seconds after a brand-new sign-in (COCH-50): one screen that connects Apple
/// Health, shows the runs coming in, and lands on a filled 「数据」 tab.
///
/// Returning runners never see it and never wait for it. The guide finished or skipped for this
/// account, sync already on, or runs already on this phone decide it on the spot; while the
/// remaining two questions are answered (would HealthKit still show its access sheet, does this
/// account's cached dashboard hold runs) nothing covers the app. It covers the app only once
/// both answers say it is needed.
///
/// One guide per account: every account change starts a new generation, and an answer or
/// import result from an earlier one is dropped.
///
/// Pure state: the app runs the effects (HealthKit, the sync, `UserDefaults`, the tab switch).
public struct FirstRunGuide: Equatable, Sendable {
    /// How long the closing line stays before the dashboard takes over.
    public static let closingBeat: Duration = .milliseconds(1200)

    public enum Phase: Equatable, Sendable {
        /// Nobody signed in: the welcome screen is up.
        case signedOut
        /// Signed in, nothing local: waiting for HealthKit and the cached dashboard. Not shown.
        case checking
        /// Not shown: a returning runner, or the guide is done.
        case hidden
        /// The connect screen: 「开启 Apple 健康同步」 or 「先逛逛」.
        case prompt
        /// Access asked, nothing read yet.
        case connecting
        /// Runs coming in.
        case syncing(Progress)
        /// Done: how many runs came in, shown for a moment.
        case celebrating(runs: Int)
        /// Done, but Health gave no runs: a quiet line, no celebration.
        case noRunsYet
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

    /// What is known about this phone without asking HealthKit or the disk.
    public struct Facts: Equatable, Sendable {
        /// The signed-in account (`AppSettings.accountKey`); nil when signed out.
        public var accountKey: String?
        /// This account finished or skipped the guide before.
        public var isCompleted: Bool
        /// Runs already on this phone: synced before, or recorded with the coach.
        public var hasLocalRuns: Bool
        /// Running sync already on: this runner connected Health before.
        public var syncEnabled: Bool

        public init(accountKey: String?, isCompleted: Bool, hasLocalRuns: Bool, syncEnabled: Bool) {
            self.accountKey = accountKey
            self.isCompleted = isCompleted
            self.hasLocalRuns = hasLocalRuns
            self.syncEnabled = syncEnabled
        }

        var isReturning: Bool { isCompleted || hasLocalRuns || syncEnabled }
    }

    public enum Event: Equatable, Sendable {
        /// At launch and whenever the account changes.
        case account(Facts)
        /// HealthKit's answer: whether its access sheet would still appear.
        case healthAccess(needsRequest: Bool)
        /// Whether this account's dashboard cached on this phone lists any run.
        case cachedDashboard(hasRuns: Bool)
        case connectTapped
        case progress(Progress)
        case importFinished(HealthImportResult)
        /// 「先逛逛」.
        case skipped
        case closingBeatEnded
    }

    public enum Effect: Equatable, Sendable {
        case checkHealthAccess
        case checkCachedDashboard
        /// Ask for access, then import every run and keep syncing new ones.
        case connectHealth
        /// Remember for good that this account is done with the guide.
        case markCompleted(accountKey: String)
        /// Refresh the 「数据」 tab and bring it forward (unless a workout holds the coach tab).
        case showDataTab
        /// Send `.closingBeatEnded` after `closingBeat`.
        case endClosingBeatLater
    }

    public private(set) var phase: Phase = .signedOut
    /// The account this guide is for.
    public private(set) var accountKey: String?
    /// Bumped on every account change; async answers carry the one they were asked in.
    public private(set) var generation = 0
    private var healthNeedsRequest: Bool?
    private var cacheHasRuns: Bool?

    public init() {}

    /// The guide covers the app. Never while checking: a returning runner's dashboard stays on
    /// screen from the first frame.
    public var isPresented: Bool {
        switch phase {
        case .signedOut, .checking, .hidden: false
        case .prompt, .connecting, .syncing, .celebrating, .noRunsYet: true
        }
    }

    /// `generation`: the one the event's work was started in, for answers that arrive later;
    /// nil for what happens now (a tap, the account itself).
    @discardableResult
    public mutating func handle(_ event: Event, generation asked: Int? = nil) -> [Effect] {
        if let asked, asked != generation { return [] }
        switch event {
        case .account(let facts):
            return accountChanged(facts)

        case .healthAccess(let needsRequest):
            guard phase == .checking else { return [] }
            healthNeedsRequest = needsRequest
            resolve()
            return []

        case .cachedDashboard(let hasRuns):
            guard phase == .checking else { return [] }
            cacheHasRuns = hasRuns
            resolve()
            return []

        case .connectTapped:
            guard phase == .prompt else { return [] }
            phase = .connecting
            return [.connectHealth]

        case .progress(let progress):
            if isImporting { phase = .syncing(progress) }
            return []

        case .importFinished(let result):
            guard isImporting else { return [] }
            switch result {
            case .imported(let runs) where runs > 0:
                phase = .celebrating(runs: runs)
                return completed() + [.endClosingBeatLater]
            case .imported, .empty:
                // never 「点亮了 0 次跑步」
                phase = .noRunsYet
                return completed() + [.endClosingBeatLater]
            case .failed, .busy:
                // the 「数据」 tab's card shows the error or the sync still running
                phase = .hidden
                return completed()
            case .cancelled:
                phase = .hidden
                return []
            }

        case .skipped:
            switch phase {
            case .prompt, .connecting, .syncing:
                // an import already started keeps going; the 「数据」 tab shows its progress
                phase = .hidden
                return completed()
            default:
                return []
            }

        case .closingBeatEnded:
            switch phase {
            case .celebrating, .noRunsYet: phase = .hidden
            default: break
            }
            return []
        }
    }

    private mutating func accountChanged(_ facts: Facts) -> [Effect] {
        guard let key = facts.accountKey else {
            if accountKey != nil || phase != .signedOut { generation += 1 }
            accountKey = nil
            phase = .signedOut
            return []
        }
        if key != accountKey {
            generation += 1
            accountKey = key
            healthNeedsRequest = nil
            cacheHasRuns = nil
        } else if phase != .signedOut {
            // the same account again: what is under way keeps going; a guide not yet started
            // steps aside if this account turned out to be a returning one meanwhile
            switch phase {
            case .checking where facts.isReturning, .prompt where facts.isReturning: phase = .hidden
            default: break
            }
            return []
        }
        if facts.isReturning {
            phase = .hidden
            return []
        }
        phase = .checking
        return [.checkHealthAccess, .checkCachedDashboard]
    }

    /// Both answers in: a cached dashboard with runs or Health already decided means a
    /// returning runner; otherwise the guide.
    private mutating func resolve() {
        if cacheHasRuns == true || healthNeedsRequest == false {
            phase = .hidden
        } else if cacheHasRuns == false, healthNeedsRequest == true {
            phase = .prompt
        }
    }

    private func completed() -> [Effect] {
        guard let accountKey else { return [.showDataTab] }
        return [.markCompleted(accountKey: accountKey), .showDataTab]
    }

    private var isImporting: Bool {
        switch phase {
        case .connecting, .syncing: true
        default: false
        }
    }
}

/// The accounts that are done with the guide on this phone, newest last. Kept per account, so
/// another account (or a deleted one signed up again) still gets the guide; deleting an account
/// forgets it. Only a hash of each account key is kept: an invite account's key holds its code.
public struct FirstRunCompletions: Equatable, Sendable {
    /// Where the list is kept between launches.
    public static let defaultsKey = "first_run_guide_completed_accounts"
    /// More accounts than one phone will see; the oldest go first.
    public static let limit = 20

    /// Hashes, as stored.
    public private(set) var stored: [String]

    public init(stored: [String] = []) {
        self.stored = Array(stored.suffix(Self.limit))
    }

    public func contains(_ accountKey: String) -> Bool { stored.contains(Self.digest(accountKey)) }

    public mutating func mark(_ accountKey: String) {
        let digest = Self.digest(accountKey)
        stored.removeAll { $0 == digest }
        stored.append(digest)
        if stored.count > Self.limit { stored.removeFirst(stored.count - Self.limit) }
    }

    public mutating func forget(_ accountKey: String) {
        let digest = Self.digest(accountKey)
        stored.removeAll { $0 == digest }
    }

    static func digest(_ accountKey: String) -> String {
        SHA256.hash(data: Data(accountKey.utf8)).map { String(format: "%02x", $0) }.joined()
    }
}

/// The guide's words, kept here so they are checked with the rest of the release copy.
public enum FirstRunCopy {
    public static let title = "连接 Apple 健康"
    public static let headline = "10 秒点亮你的跑步地图"
    public static let detail = "只读取 Apple 健康里的跑步记录。地图上每条轨迹的起点和终点附近 200 米默认自动隐藏，保护你的住址隐私。"
    public static let connect = "开启 Apple 健康同步"
    public static let skip = "先逛逛"
    public static let skipWhileSyncing = "先去看看，同步在后台继续"
    public static let connecting = "正在连接 Apple 健康…"
    public static let noRunsYet = "还没有读到跑步记录"
    public static let noRunsYetDetail = "跑完第一次就会出现在这里。如果刚才没有允许读取，可以在「健康」App 里打开，再点「数据」页左上角的同步。"

    public static func progress(_ progress: FirstRunGuide.Progress) -> String {
        switch progress.stage {
        case .reading: "已发现 \(progress.total) 次跑步，正在点亮你的轨迹…"
        case .uploading: "已同步 \(progress.done) 次跑步…"
        }
    }

    public static func celebration(runs: Int) -> String { "点亮了 \(runs) 次跑步" }
}
