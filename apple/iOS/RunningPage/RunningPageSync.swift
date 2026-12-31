import CoachKit
import CoreLocation
import Foundation
import HealthKit
import Observation
import UIKit

/// Publishes the owner's runs to their running_page site (docs/spec.md 11.1, COCH-23).
///
/// Every run in Apple Health, whether recorded by coach-w or the watch's own Workout app, goes to
/// the coach-w server (`POST /v1/running-page/workouts`), which starts the running_page workflow.
/// HealthKit wakes the app in the background when a workout or route is saved, so nothing has to
/// stay open. Raw routes only go to the server; running_page trims their ends before publishing.
///
/// This is the one place outside the mirror receiver that reads HealthKit (AGENTS.md).
@MainActor
@Observable
final class RunningPageSync {
    static let shared = RunningPageSync()

    /// Off by default: only the owner's athlete ID may publish (server allowlist).
    private(set) var isEnabled: Bool
    private(set) var isSyncing = false
    private(set) var lastSyncAt: Date?
    private(set) var lastError: String?
    /// While importing history, e.g. "正在上传 50/120".
    private(set) var historyStatus: String?
    /// While importing history: how far along, for a progress bar.
    private(set) var progress: SyncProgress?
    /// Whether Health has not been asked for access yet (the 「数据」 tab shows its welcome card).
    private(set) var needsHealthAccess = false
    /// Goes up whenever runs reach the server, so the dashboard knows to reload.
    private(set) var syncGeneration = 0
    var syncedCount: Int { state.ledger.count }

    struct SyncProgress: Equatable {
        enum Stage { case reading, uploading }
        let stage: Stage
        let done: Int
        let total: Int
        var fraction: Double { total > 0 ? Double(done) / Double(total) : 0 }
    }

    /// How far back the background sync looks when it is first turned on; older runs come
    /// with "sync all history".
    static let autoLookback: TimeInterval = 24 * 3600
    /// Runs this recent are read again on every sync, to pick up a route HealthKit attached late.
    static let recentWindow: TimeInterval = 48 * 3600

    private let store = HKHealthStore()
    private var settings: AppSettings?
    private var state: PersistedState
    private var observers: [HKObserverQuery] = []
    private var runAgain = false
    /// Bumped by `forgetAccount()`: a sync or import still awaiting HealthKit or the server when
    /// the account went away checks it after every suspension and stops without writing back
    /// the old account's ledger, anchor or status (COCH-41).
    private var accountGeneration = 0
    private var notificationTokens: [NSObjectProtocol] = []
    private var backgroundTask: UIBackgroundTaskIdentifier = .invalid

    private struct PersistedState: Codable {
        var ledger = RunningPageLedger()
        /// `HKQueryAnchor` archived; nil until the first background sync.
        var anchor: Data?
        /// Runs before this are left to the history import.
        var autoSince: Date?
        var lastSyncAt: Date?
        /// Set once the full history import has finished; until then 「立即同步」 resumes it.
        /// Optional so state saved before COCH-29's review still decodes (nil reads as not yet).
        var historyImported: Bool?
    }

    private static var stateURL: URL {
        URL.applicationSupportDirectory.appending(path: "running_page/state.json")
    }

    private init() {
        isEnabled = UserDefaults.standard.bool(forKey: "running_page_sync")
        state = (try? Data(contentsOf: Self.stateURL)).flatMap { try? JSONDecoder().decode(PersistedState.self, from: $0) }
            ?? PersistedState()
        lastSyncAt = state.lastSyncAt
    }

    // MARK: - Lifecycle

    /// At launch, including a background launch by HealthKit: the observer queries have to be
    /// running again before HealthKit delivers what woke the app.
    func install(settings: AppSettings) {
        self.settings = settings
        let center = NotificationCenter.default
        // Locked when HealthKit called: catch up once the data is readable again.
        for name in [UIApplication.protectedDataDidBecomeAvailableNotification, UIApplication.didBecomeActiveNotification] {
            notificationTokens.append(center.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.syncSoon(reason: "app active") }
            })
        }
        if isEnabled { startObserving() }
    }

    /// Asks HealthKit whether the access sheet would still appear. It never says what was granted.
    func refreshHealthAccess() async {
        guard HKHealthStore.isHealthDataAvailable() else {
            needsHealthAccess = false
            return
        }
        let status = try? await store.statusForAuthorizationRequest(toShare: HealthTypes.share, read: HealthTypes.read)
        needsHealthAccess = status == .shouldRequest
    }

    /// For the first-run guide (COCH-50): whether HealthKit's access sheet would still appear.
    func healthAccessNeeded() async -> Bool {
        await refreshHealthAccess()
        return needsHealthAccess
    }

    /// The first-run guide's progress line, in CoachKit's terms.
    var guideProgress: FirstRunGuide.Progress? {
        progress.map {
            FirstRunGuide.Progress(stage: $0.stage == .reading ? .reading : .uploading, done: $0.done, total: $0.total)
        }
    }

    /// The 「数据」 tab's one button: ask for Health access, keep syncing new runs from now on, and
    /// bring in every past run right away. Says how this call's import ended (COCH-50).
    @discardableResult
    func connectHealth() async -> HealthImportResult {
        diag("running_page", "connect health tapped")
        let gen = accountGeneration
        do {
            try await store.requestAuthorization(toShare: HealthTypes.share, read: HealthTypes.read)
        } catch {
            diag("running_page", "authorization failed: \(error.localizedDescription)")
        }
        guard gen == accountGeneration else { return staleAccount("connect") }
        await refreshHealthAccess()
        guard gen == accountGeneration else { return staleAccount("connect") }
        if !isEnabled, state.autoSince == nil {
            state.autoSince = Date.now.addingTimeInterval(-Self.autoLookback)
            save()
        }
        // history first: an observer query registered now calls back at once, and its sync
        // would take `isSyncing` and make the import skip itself
        let result = await syncAllHistory()
        // signed out while importing: sync stays off for the next account
        guard gen == accountGeneration else { return staleAccount("connect") }
        if !isEnabled {
            isEnabled = true
            UserDefaults.standard.set(true, forKey: "running_page_sync")
        }
        startObserving()
        return result
    }

    /// The 「立即同步」 button: everything on the first go (or after an interrupted first import),
    /// otherwise what is new.
    func syncNow() async {
        switch RunningSyncPlan.next(isEnabled: isEnabled, historyImported: state.historyImported) {
        case .connect: await connectHealth()
        case .history: await syncAllHistory()
        case .incremental: await syncNew(reason: "sync now")
        }
    }

    /// Sign-out or account deletion (COCH-41): what was delivered for that account means
    /// nothing for the next one. Sync stops; the next account connects Apple Health afresh and
    /// sends its whole history.
    func forgetAccount() {
        accountGeneration &+= 1
        runAgain = false
        setEnabled(false)
        stopObserving()
        historyStatus = nil
        progress = nil
        state = PersistedState()
        lastSyncAt = nil
        lastError = nil
        save()
        diag("running_page", "sync state cleared for an account change")
    }

    func setEnabled(_ on: Bool) {
        guard on != isEnabled else { return }
        isEnabled = on
        UserDefaults.standard.set(on, forKey: "running_page_sync")
        diag("running_page", on ? "sync turned on" : "sync turned off")
        if on {
            if state.autoSince == nil {
                state.autoSince = Date.now.addingTimeInterval(-Self.autoLookback)
                save()
            }
            let gen = accountGeneration
            Task {
                do {
                    try await store.requestAuthorization(toShare: HealthTypes.share, read: HealthTypes.read)
                } catch {
                    diag("running_page", "authorization failed: \(error.localizedDescription)")
                }
                guard gen == accountGeneration, isEnabled else { return }
                startObserving()
            }
        } else {
            stopObserving()
            lastError = nil
        }
    }

    private func startObserving() {
        guard observers.isEmpty else { return }
        for type in [HKObjectType.workoutType(), HKSeriesType.workoutRoute()] {
            let query = HKObserverQuery(sampleType: type, predicate: nil) { [weak self] _, completion, error in
                let done = Completion(completion)
                if let error {
                    diag("running_page", "observer error: \(error.localizedDescription)")
                    done.call()
                    return
                }
                Task { @MainActor in
                    await self?.syncNew(reason: "health update")
                    // tell HealthKit we are done, or it backs off further deliveries
                    done.call()
                }
            }
            store.execute(query)
            observers.append(query)
            store.enableBackgroundDelivery(for: type, frequency: .immediate) { ok, error in
                if !ok { diag("running_page", "background delivery not enabled: \(error?.localizedDescription ?? "?")") }
            }
        }
    }

    private func stopObserving() {
        observers.forEach(store.stop)
        observers.removeAll()
        store.disableAllBackgroundDelivery { _, _ in }
    }

    private func syncSoon(reason: String) {
        guard isEnabled else { return }
        Task { await syncNew(reason: reason) }
    }

    // MARK: - Sync

    /// New and recently changed runs since sync was turned on. Safe to call any time: concurrent
    /// calls fold into one more pass, and the ledger keeps a run from going up twice.
    func syncNew(reason: String) async {
        guard isEnabled, let settings, settings.isConfigured else { return }
        guard !isSyncing else {
            runAgain = true
            return
        }
        guard UIApplication.shared.isProtectedDataAvailable else {
            diag("running_page", "phone locked, sync deferred (\(reason))")
            return
        }
        let gen = accountGeneration
        isSyncing = true
        beginBackgroundTime("running_page sync")
        defer {
            isSyncing = false
            endBackgroundTime()
        }
        repeat {
            runAgain = false
            do {
                let since = state.autoSince ?? Date.now.addingTimeInterval(-Self.autoLookback)
                let (added, anchor) = try await newRuns(since: since)
                try checkAccount(gen)
                let recentStart = max(since, Date.now.addingTimeInterval(-Self.recentWindow))
                let recent = try await runs(since: recentStart)
                try checkAccount(gen)
                let workouts = try await convert(added + recent)
                try checkAccount(gen)
                let sent = try await upload(state.ledger.pending(workouts), settings: settings, generation: gen)
                try checkAccount(gen)
                state.anchor = anchor
                finish(sent: sent, reason: reason)
            } catch {
                guard gen == accountGeneration else {
                    staleAccount(reason)
                    return
                }
                fail(error)
            }
        } while runAgain && gen == accountGeneration
    }

    /// Every run in Apple Health. Repeatable: what the server already has is skipped here, and
    /// the server merges by workout id anyway.
    ///
    /// Health answering with no usable runs leaves the history unimported: reading may simply
    /// not have been allowed (HealthKit never says), and once it is, 「立即同步」 must bring in
    /// everything, not only the last day (COCH-50).
    @discardableResult
    func syncAllHistory() async -> HealthImportResult {
        guard let settings, settings.isConfigured else { return .cancelled }
        guard !isSyncing else { return .busy }
        guard UIApplication.shared.isProtectedDataAvailable else {
            lastError = "手机锁屏时读不到健康数据，解锁后再试。"
            return .failed
        }
        let gen = accountGeneration
        isSyncing = true
        beginBackgroundTime("running_page history")
        defer {
            isSyncing = false
            historyStatus = nil
            progress = nil
            endBackgroundTime()
        }
        diag("running_page", "history import started")
        do {
            historyStatus = "正在读取健康数据…"
            let all = try await runs(since: nil)
            try checkAccount(gen)
            progress = SyncProgress(stage: .reading, done: 0, total: all.count)
            let workouts = try await convert(all) { done, total in
                guard gen == self.accountGeneration else { return }
                self.historyStatus = "正在读取健康数据 \(done)/\(total)"
                self.progress = SyncProgress(stage: .reading, done: done, total: total)
            }
            try checkAccount(gen)
            let pending = state.ledger.pending(workouts)
            historyStatus = "正在同步 0/\(pending.count)"
            progress = SyncProgress(stage: .uploading, done: 0, total: pending.count)
            let sent = try await upload(pending, settings: settings, generation: gen) { done in
                self.historyStatus = "正在同步 \(done)/\(pending.count)"
                self.progress = SyncProgress(stage: .uploading, done: done, total: pending.count)
            }
            try checkAccount(gen)
            // runs that convert to nothing (no distance, e.g. distance reading not allowed) count
            // as none: a later sync, once allowed, must import the whole history
            if RunningSyncPlan.historyImported(afterReading: workouts.count) { state.historyImported = true }
            finish(sent: sent, reason: "history (\(workouts.count) runs)")
            return workouts.isEmpty ? .empty : .imported(runs: workouts.count)
        } catch {
            guard gen == accountGeneration else { return staleAccount("history") }
            // locked mid-import: the unlock notification carries on with it
            return fail(error) ? .failed : .busy
        }
    }

    /// A little more time when the app goes to the background mid-sync; only one sync runs at
    /// a time, so one identifier is enough.
    private func beginBackgroundTime(_ name: String) {
        backgroundTask = UIApplication.shared.beginBackgroundTask(withName: name) { [weak self] in
            MainActor.assumeIsolated { self?.endBackgroundTime() }
        }
    }

    private func endBackgroundTime() {
        guard backgroundTask != .invalid else { return }
        UIApplication.shared.endBackgroundTask(backgroundTask)
        backgroundTask = .invalid
    }

    /// Thrown after a suspension when `forgetAccount()` ran meanwhile; never reaches `fail`.
    private struct AccountChanged: Error {}

    private func checkAccount(_ generation: Int) throws {
        guard generation == accountGeneration else { throw AccountChanged() }
    }

    @discardableResult
    private func staleAccount(_ what: String) -> HealthImportResult {
        diag("running_page", "account changed mid-sync, dropped (\(what))")
        return .cancelled
    }

    private func finish(sent: Int, reason: String) {
        state.lastSyncAt = .now
        lastSyncAt = state.lastSyncAt
        lastError = nil
        if sent > 0 { syncGeneration += 1 }
        save()
        diag("running_page", "synced \(sent) runs (\(reason))")
    }

    /// Whether it was a real failure; false when the phone locked mid-sync, which picks up
    /// again by itself.
    @discardableResult
    private func fail(_ error: Error) -> Bool {
        if let hk = error as? HKError, hk.code == .errorDatabaseInaccessible {
            // locked mid-sync: the unlock notification brings us back
            diag("running_page", "health data locked, sync deferred")
            return false
        }
        lastError = error.localizedDescription
        diag("running_page", "sync failed: \(error.localizedDescription)")
        return true
    }

    private func save() {
        do {
            let url = Self.stateURL
            try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            // readable in the background after the first unlock, like the workout records
            try JSONEncoder().encode(state).write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        } catch {
            diag("running_page", "saving state failed: \(error.localizedDescription)")
        }
    }

    // MARK: - Upload

    /// Uploads oldest first in batches; each acknowledged batch goes into the ledger at once, so
    /// an interrupted import picks up where it stopped. Returns how many runs went up.
    private func upload(
        _ workouts: [RunningPageWorkout], settings: AppSettings, generation: Int,
        progress: ((Int) -> Void)? = nil
    ) async throws -> Int {
        // the credentials go in per request (`RunningPageUpload.carrying`), so a token refreshed
        // halfway through a long import is picked up by the next batch
        let batches = RunningPageUpload.batches(workouts, inviteCode: "", athleteID: "")
        var done = 0
        for batch in batches {
            try await RunningPageClient.send(batch, settings: settings) { generation == self.accountGeneration }
            // the old account's acknowledgement must not land in the next account's ledger
            try checkAccount(generation)
            state.ledger.markSynced(batch.workouts)
            save()
            done += batch.workouts.count
            progress?(done)
        }
        return done
    }

    // MARK: - HealthKit

    private static func runningPredicate(since: Date?) -> NSPredicate {
        var parts = [HKQuery.predicateForWorkouts(with: .running)]
        if let since { parts.append(HKQuery.predicateForSamples(withStart: since, end: nil)) }
        return NSCompoundPredicate(andPredicateWithSubpredicates: parts)
    }

    /// Runs added since the saved anchor (the first time: since sync was turned on).
    private func newRuns(since: Date) async throws -> ([HKWorkout], Data?) {
        let anchor = state.anchor.flatMap {
            try? NSKeyedUnarchiver.unarchivedObject(ofClass: HKQueryAnchor.self, from: $0)
        }
        let query = HKAnchoredObjectQueryDescriptor(
            predicates: [.workout(Self.runningPredicate(since: since))], anchor: anchor
        )
        let result = try await query.result(for: store)
        let data = try? NSKeyedArchiver.archivedData(withRootObject: result.newAnchor, requiringSecureCoding: true)
        return (result.addedSamples, data)
    }

    private func runs(since: Date?) async throws -> [HKWorkout] {
        let query = HKSampleQueryDescriptor(
            predicates: [.workout(Self.runningPredicate(since: since))],
            sortDescriptors: [SortDescriptor(\.startDate)]
        )
        return try await query.result(for: store)
    }

    private func convert(
        _ workouts: [HKWorkout], progress: ((Int, Int) -> Void)? = nil
    ) async throws -> [RunningPageWorkout] {
        var seen = Set<UUID>()
        let unique = workouts.filter { seen.insert($0.uuid).inserted }
        var result: [RunningPageWorkout] = []
        for (index, workout) in unique.enumerated() {
            if let converted = RunningPageWorkout(run: try await run(from: workout)) {
                result.append(converted)
            }
            progress?(index + 1, unique.count)
        }
        return result
    }

    private func run(from workout: HKWorkout) async throws -> RunningPageRun {
        let metadata = workout.metadata ?? [:]
        let isIndoor = (metadata[HKMetadataKeyIndoorWorkout] as? NSNumber)?.boolValue ?? false
        let distance = workout.statistics(for: HKQuantityType(.distanceWalkingRunning))?.sumQuantity()
            ?? workout.totalDistance
        let heartRate = workout.statistics(for: HKQuantityType(.heartRate))?.averageQuantity()
        let elevation = metadata[HKMetadataKeyElevationAscended] as? HKQuantity
        let timeZone = (metadata[HKMetadataKeyTimeZone] as? String).flatMap(TimeZone.init(identifier:)) ?? .current
        return RunningPageRun(
            id: workout.uuid.uuidString,
            start: workout.startDate,
            end: workout.endDate,
            duration: workout.duration,
            distanceM: distance?.doubleValue(for: .meter()) ?? 0,
            isIndoor: isIndoor,
            avgHeartRate: heartRate?.doubleValue(for: .count().unitDivided(by: .minute())),
            elevationUpM: elevation?.doubleValue(for: .meter()),
            route: isIndoor ? [] : try await route(of: workout),
            timeZone: timeZone
        )
    }

    private func route(of workout: HKWorkout) async throws -> [RunningPageRun.Point] {
        let routes = try await HKSampleQueryDescriptor(
            predicates: [.sample(type: HKSeriesType.workoutRoute(), predicate: HKQuery.predicateForObjects(from: workout))],
            sortDescriptors: [SortDescriptor(\.startDate)]
        ).result(for: store)
        var points: [RunningPageRun.Point] = []
        for case let route as HKWorkoutRoute in routes {
            for try await location in HKWorkoutRouteQueryDescriptor(route).results(for: store) {
                points.append(.init(latitude: location.coordinate.latitude, longitude: location.coordinate.longitude))
            }
        }
        return points
    }
}

/// HealthKit's observer completion handler, carried into the main actor.
private struct Completion: @unchecked Sendable {
    let call: () -> Void
    init(_ handler: @escaping () -> Void) { call = handler }
}

// MARK: - Server

enum RunningPageError: LocalizedError {
    case invalidBaseURL
    case unknownInvite
    case notAllowed
    case disabled
    case rejected
    case server(Int)

    var errorDescription: String? {
        switch self {
        case .invalidBaseURL: "服务地址不对"
        case .unknownInvite: "登录已过期，请到设置里重新登录"
        case .notAllowed: "这台手机还没开通跑步同步"
        case .disabled: "跑步同步暂未开放"
        case .rejected: "有几次跑步没能同步，请稍后再试"
        case .server: "服务暂时不可用，请稍后再试"
        }
    }
}

enum RunningPageClient {
    static let attempts = 3

    /// One batch, retried on network errors and 5xx. Client errors are final. Bearer when
    /// signed in (a 401 refreshes the token once), the invite code otherwise.
    @MainActor
    static func send(
        _ upload: RunningPageUpload, settings: AppSettings, stillCurrent: @MainActor () -> Bool = { true }
    ) async throws {
        let base = settings.apiBaseURL
        guard ServerAddress.parse(base) != nil else { throw RunningPageError.invalidBaseURL }
        var lastError: Error = RunningPageError.server(0)
        for attempt in 1...attempts {
            // a retry after sign-out would carry the old account's runs under the next one's token
            guard stillCurrent() else { throw CancellationError() }
            do {
                let (_, status) = try await settings.perform { credentials in
                    try upload.request(base: base, credentials: credentials)
                }
                switch status {
                case 200: return
                case 401: throw RunningPageError.unknownInvite
                case 403: throw RunningPageError.notAllowed
                case 404: throw RunningPageError.disabled
                case 422: throw RunningPageError.rejected
                case 400..<500: throw RunningPageError.server(status)
                default: lastError = RunningPageError.server(status)
                }
            } catch let error as RunningPageError {
                throw error
            } catch {
                lastError = error
            }
            if attempt < attempts { try await Task.sleep(for: .seconds(2 * attempt)) }
        }
        throw lastError
    }
}
