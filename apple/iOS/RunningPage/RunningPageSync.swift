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
    var syncedCount: Int { state.ledger.count }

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
    private var notificationTokens: [NSObjectProtocol] = []
    private var backgroundTask: UIBackgroundTaskIdentifier = .invalid

    private struct PersistedState: Codable {
        var ledger = RunningPageLedger()
        /// `HKQueryAnchor` archived; nil until the first background sync.
        var anchor: Data?
        /// Runs before this are left to the history import.
        var autoSince: Date?
        var lastSyncAt: Date?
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
            Task {
                do {
                    try await store.requestAuthorization(toShare: HealthTypes.share, read: HealthTypes.read)
                } catch {
                    diag("running_page", "authorization failed: \(error.localizedDescription)")
                }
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
                let recentStart = max(since, Date.now.addingTimeInterval(-Self.recentWindow))
                let recent = try await runs(since: recentStart)
                let workouts = try await convert(added + recent)
                let sent = try await upload(state.ledger.pending(workouts), settings: settings)
                state.anchor = anchor
                finish(sent: sent, reason: reason)
            } catch {
                fail(error)
            }
        } while runAgain
    }

    /// Every run in Apple Health. Repeatable: what the server already has is skipped here, and
    /// the server merges by workout id anyway.
    func syncAllHistory() async {
        guard let settings, settings.isConfigured, !isSyncing else { return }
        guard UIApplication.shared.isProtectedDataAvailable else {
            lastError = "手机锁屏时读不到健康数据，解锁后再试。"
            return
        }
        isSyncing = true
        beginBackgroundTime("running_page history")
        defer {
            isSyncing = false
            historyStatus = nil
            endBackgroundTime()
        }
        diag("running_page", "history import started")
        do {
            historyStatus = "正在读取健康数据…"
            let all = try await runs(since: nil)
            let workouts = try await convert(all) { done, total in
                self.historyStatus = "正在读取健康数据 \(done)/\(total)"
            }
            let pending = state.ledger.pending(workouts)
            historyStatus = "正在上传 0/\(pending.count)"
            let sent = try await upload(pending, settings: settings) { done in
                self.historyStatus = "正在上传 \(done)/\(pending.count)"
            }
            finish(sent: sent, reason: "history (\(workouts.count) runs)")
        } catch {
            fail(error)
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

    private func finish(sent: Int, reason: String) {
        state.lastSyncAt = .now
        lastSyncAt = state.lastSyncAt
        lastError = nil
        save()
        diag("running_page", "synced \(sent) runs (\(reason))")
    }

    private func fail(_ error: Error) {
        if let hk = error as? HKError, hk.code == .errorDatabaseInaccessible {
            // locked mid-sync: the unlock notification brings us back
            diag("running_page", "health data locked, sync deferred")
            return
        }
        lastError = error.localizedDescription
        diag("running_page", "sync failed: \(error.localizedDescription)")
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
        _ workouts: [RunningPageWorkout], settings: AppSettings, progress: ((Int) -> Void)? = nil
    ) async throws -> Int {
        let batches = RunningPageUpload.batches(
            workouts, inviteCode: settings.trimmedInviteCode, athleteID: settings.athleteID
        )
        var done = 0
        for batch in batches {
            try await RunningPageClient.send(batch, baseURL: settings.apiBaseURL)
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
        case .invalidBaseURL: "服务器地址无效"
        case .unknownInvite: "邀请码无效"
        case .notAllowed: "服务器没有允许这台手机的运动者 ID 发布跑步记录"
        case .disabled: "服务器没有开启 running_page 同步"
        case .rejected: "服务器拒收了跑步记录（数据格式不对）"
        case .server(let code): "服务器错误（\(code)）"
        }
    }
}

enum RunningPageClient {
    static let attempts = 3

    /// One batch, retried on network errors and 5xx. Client errors are final.
    static func send(_ upload: RunningPageUpload, baseURL: String) async throws {
        guard let base = ServerAddress.parse(baseURL) else { throw RunningPageError.invalidBaseURL }
        var request = URLRequest(url: base.appending(path: "v1/running-page/workouts"), timeoutInterval: 60)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(upload)
        var lastError: Error = RunningPageError.server(0)
        for attempt in 1...attempts {
            do {
                let (_, response) = try await URLSession.shared.data(for: request)
                let status = (response as? HTTPURLResponse)?.statusCode ?? 0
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
