import Foundation

// The owner's runs relayed to a public running_page site (docs/spec.md 11.1, COCH-23).
// The phone reads them from HealthKit, turns them into Health Auto Export (HAE) Workouts JSON v2
// and posts them to `POST /v1/running-page/workouts` (server/src/coachw/api/running_page.py).

/// One run as read from HealthKit, before it becomes HAE JSON. No HealthKit types here.
public struct RunningPageRun: Sendable, Equatable {
    public struct Point: Sendable, Equatable {
        public let latitude: Double
        public let longitude: Double

        public init(latitude: Double, longitude: Double) {
            self.latitude = latitude
            self.longitude = longitude
        }
    }

    /// `HKWorkout.uuid.uuidString`
    public let id: String
    public let start: Date
    public let end: Date
    /// Seconds (`HKWorkout.duration`)
    public let duration: TimeInterval
    public let distanceM: Double
    public let isIndoor: Bool
    public let avgHeartRate: Double?
    public let elevationUpM: Double?
    public let route: [Point]
    /// Where the run happened (`HKMetadataKeyTimeZone`), else the phone's zone.
    public let timeZone: TimeZone

    public init(
        id: String, start: Date, end: Date, duration: TimeInterval, distanceM: Double,
        isIndoor: Bool, avgHeartRate: Double? = nil, elevationUpM: Double? = nil,
        route: [Point] = [], timeZone: TimeZone = .current
    ) {
        self.id = id
        self.start = start
        self.end = end
        self.duration = duration
        self.distanceM = distanceM
        self.isIndoor = isIndoor
        self.avgHeartRate = avgHeartRate
        self.elevationUpM = elevationUpM
        self.route = route
        self.timeZone = timeZone
    }
}

/// One workout in HAE Workouts JSON v2, as `run_page/health_auto_export_sync.py` reads it.
public struct RunningPageWorkout: Codable, Sendable, Equatable {
    public struct Quantity: Codable, Sendable, Equatable {
        public let qty: Double
        public let units: String
    }

    public struct RoutePoint: Codable, Sendable, Equatable {
        public let latitude: Double
        public let longitude: Double
    }

    public static let outdoorName = "Outdoor Run"
    public static let indoorName = "Indoor Run"
    /// Same floor as running_page and the server: shorter runs are not runs.
    public static let minDistanceM = 0.1

    public let id: String
    public let name: String
    public let start: String
    public let end: String
    public let duration: Double
    public let distance: Quantity
    public let isIndoor: Bool
    public let avgHeartRate: Quantity?
    public let elevationUp: Quantity?
    public let route: [RoutePoint]?

    /// Nil for what running_page would refuse: no distance, no duration, ending before it starts.
    public init?(run: RunningPageRun) {
        guard !run.id.isEmpty,
              run.duration.isFinite, run.duration > 0,
              run.distanceM.isFinite, run.distanceM > Self.minDistanceM,
              run.end >= run.start else { return nil }
        id = run.id
        name = run.isIndoor ? Self.indoorName : Self.outdoorName
        start = Self.haeTime(run.start, in: run.timeZone)
        end = Self.haeTime(run.end, in: run.timeZone)
        duration = run.duration
        distance = Quantity(qty: run.distanceM, units: "m")
        isIndoor = run.isIndoor
        if let bpm = run.avgHeartRate, bpm.isFinite, bpm > 0, bpm < 300 {
            avgHeartRate = Quantity(qty: bpm.rounded(), units: "bpm")
        } else {
            avgHeartRate = nil
        }
        if let up = run.elevationUpM, up.isFinite, up >= 0 {
            elevationUp = Quantity(qty: up, units: "m")
        } else {
            elevationUp = nil
        }
        let points = run.route
            .filter { $0.latitude.isFinite && $0.longitude.isFinite }
            .filter { (-90...90).contains($0.latitude) && (-180...180).contains($0.longitude) }
            .map { RoutePoint(latitude: $0.latitude, longitude: $0.longitude) }
        // Treadmill runs have no route; an outdoor run without GPS sends none rather than [].
        route = run.isIndoor || points.isEmpty ? nil : points
    }

    /// `yyyy-MM-dd HH:mm:ss Z` in the run's own time zone, e.g. `2026-12-30 07:30:00 +0800`.
    public static func haeTime(_ date: Date, in timeZone: TimeZone) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = timeZone
        formatter.dateFormat = "yyyy-MM-dd HH:mm:ss Z"
        return formatter.string(from: date)
    }

    /// What decides whether the server already has this version of the run. A route that
    /// HealthKit attaches after the workout changes it, so the run goes up again.
    public var fingerprint: String {
        let hr = avgHeartRate.map { "\($0.qty)" } ?? "-"
        let up = elevationUp.map { "\($0.qty)" } ?? "-"
        return "\(start)|\(end)|\(duration)|\(distance.qty)|\(hr)|\(up)|\(route?.count ?? 0)"
    }
}

/// Body of `POST /v1/running-page/workouts`.
public struct RunningPageUpload: Encodable, Sendable, Equatable {
    public static let batchSize = 25

    public let inviteCode: String
    public let athleteID: String
    public let workouts: [RunningPageWorkout]
    /// Ask the server to start the running_page workflow; only the last batch of a series does.
    public let triggerSync: Bool

    enum CodingKeys: String, CodingKey {
        case inviteCode = "invite_code"
        case athleteID = "athlete_id"
        case workouts
        case triggerSync = "trigger_sync"
    }

    public init(inviteCode: String, athleteID: String, workouts: [RunningPageWorkout], triggerSync: Bool) {
        self.inviteCode = inviteCode
        self.athleteID = athleteID
        self.workouts = workouts
        self.triggerSync = triggerSync
    }

    /// Splits a series into requests of at most `size` runs, oldest first; only the last one
    /// asks for a sync, so a history import starts one workflow run instead of dozens.
    public static func batches(
        _ workouts: [RunningPageWorkout], inviteCode: String, athleteID: String, size: Int = batchSize
    ) -> [RunningPageUpload] {
        let ordered = workouts.sorted { ($0.start, $0.id) < ($1.start, $1.id) }
        let size = max(1, size)
        let chunks = stride(from: 0, to: ordered.count, by: size).map {
            Array(ordered[$0..<min($0 + size, ordered.count)])
        }
        return chunks.enumerated().map { index, chunk in
            RunningPageUpload(
                inviteCode: inviteCode, athleteID: athleteID, workouts: chunk,
                triggerSync: index == chunks.count - 1
            )
        }
    }

    /// The same batch for `credentials` (COCH-41): with a session the body carries no invite
    /// code or athlete id (the server takes the athlete from the token).
    public func carrying(_ credentials: AuthCredentials) -> RunningPageUpload {
        RunningPageUpload(
            inviteCode: credentials.bodyInviteCode, athleteID: credentials.bodyAthleteID,
            workouts: workouts, triggerSync: triggerSync
        )
    }

    /// The `POST /v1/running-page/workouts` request for this batch.
    public func request(base: String, credentials: AuthCredentials) throws -> URLRequest {
        guard let url = ServerAddress.parse(base) else { throw ProfileError.invalidBaseURL }
        var request = URLRequest(url: url.appending(path: "v1/running-page/workouts"), timeoutInterval: 60)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        credentials.apply(to: &request)
        request.httpBody = try JSONEncoder().encode(carrying(credentials))
        return request
    }
}

/// What the phone has already delivered, so neither the background sync nor a repeated history
/// import sends a run twice. Persisted as JSON next to the app's other state.
public struct RunningPageLedger: Codable, Sendable, Equatable {
    /// Workout id → fingerprint of the version the server acknowledged.
    public private(set) var synced: [String: String] = [:]

    public init() {}

    public var count: Int { synced.count }

    /// Runs the server does not have in this version yet, one per id (the last one wins).
    public func pending(_ workouts: [RunningPageWorkout]) -> [RunningPageWorkout] {
        var latest: [String: RunningPageWorkout] = [:]
        var order: [String] = []
        for workout in workouts {
            if latest[workout.id] == nil { order.append(workout.id) }
            latest[workout.id] = workout
        }
        return order.compactMap { latest[$0] }.filter { synced[$0.id] != $0.fingerprint }
    }

    public mutating func markSynced(_ workouts: [RunningPageWorkout]) {
        for workout in workouts { synced[workout.id] = workout.fingerprint }
    }
}

/// What 「立即同步」 should do (COCH-29). The full history import runs until it has finished once:
/// an import cut off after a few batches resumes from the ledger instead of falling back to the
/// incremental sync, which only looks back from the moment sync was turned on and would never
/// pick up the older runs.
public enum RunningSyncPlan: Equatable, Sendable {
    /// Ask for Health access, import everything, then keep syncing.
    case connect
    /// Import (or keep importing) every past run; the ledger skips what already went up.
    case history
    /// Only what is new since the last sync.
    case incremental

    /// `historyImported` is nil in state saved before the flag existed: import once more to be
    /// sure, which costs nothing for runs the ledger already has.
    public static func next(isEnabled: Bool, historyImported: Bool?) -> RunningSyncPlan {
        guard isEnabled else { return .connect }
        return historyImported == true ? .incremental : .history
    }

    /// Whether a finished history import counts as done (COCH-50). Not when Health gave no runs
    /// at all: reading may not have been allowed (HealthKit never says), and once it is, the
    /// next sync has to bring in the whole history, not only the last day.
    public static func historyImported(afterReading runs: Int) -> Bool { runs > 0 }
}
