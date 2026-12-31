import CoachKit
import HealthKit

/// Activities offered in the UI, and how each maps to HealthKit and the wire protocol.
///
/// coach-w coaches running only (COCH-25). This stays a table so records and frames from older
/// builds (cycling, walking, ...) still decode: unknown names read as running.
enum WorkoutActivity: String, CaseIterable, Identifiable, Sendable {
    case running

    var id: String { rawValue }

    /// Name sent as `activity` in metrics frames (docs/spec.md 6.3).
    var wireName: String { rawValue }

    var title: String {
        switch self {
        case .running: "跑步"
        }
    }

    var symbol: String {
        switch self {
        case .running: "figure.run"
        }
    }

    /// Concise display tagline shown on the iOS activity selector cards.
    var subtitle: String {
        switch self {
        case .running: "配速 · 跑姿 · 语音陪跑"
        }
    }

    /// Compact subtitle for Apple Watch workout cards.
    var watchSubtitle: String {
        switch self {
        case .running: "配速 · 跑姿"
        }
    }

    var speedTitle: String { "配速" }
    var averageSpeedTitle: String { "平均配速" }
    var speedUnit: String { "/km" }
    var cadenceTitle: String { "步频" }

    var healthKitType: HKWorkoutActivityType {
        switch self {
        case .running: .running
        }
    }

    /// Cadence comes from the step count: every offered activity is on foot.
    var derivesCadenceFromSteps: Bool { true }

    /// Speed reads as pace per km, as in the server's running profile.
    var readsSpeedAsPace: Bool { true }

    /// Cadence unit for display: steps per minute.
    var cadenceUnit: String { "spm" }

    /// How the phone's offline announcements pace themselves (docs/spec.md 7.4). Mirrors the
    /// server profiles' split lengths; coaching itself stays on the server.
    var offlineCoach: LocalCoach.Config {
        switch self {
        case .running: LocalCoach.Config(splitKm: 1)
        }
    }

    /// Activity of a record or frame. Names the app no longer offers (walking, hiking and other
    /// before COCH-24, cycling before COCH-25) read as running instead of failing to decode.
    init(wireName: String) {
        self = Self(rawValue: wireName) ?? .running
    }

    init(healthKitType: HKWorkoutActivityType) {
        self = Self.allCases.first { $0.healthKitType == healthKitType } ?? .running
    }

    /// Title for a saved record, keeping the names of activities the app no longer offers.
    static func recordTitle(wireName: String) -> String {
        if let activity = Self(rawValue: wireName) { return activity.title }
        return legacyTitles[wireName] ?? "运动"
    }

    private static let legacyTitles = ["cycling": "骑行", "walking": "步行", "hiking": "徒步", "other": "其他"]

    func configuration() -> HKWorkoutConfiguration {
        let configuration = HKWorkoutConfiguration()
        configuration.activityType = healthKitType
        configuration.locationType = .outdoor
        return configuration
    }
}

enum HealthTypes {
    static let share: Set<HKSampleType> = [HKQuantityType.workoutType(), HKSeriesType.workoutRoute()]

    static let read: Set<HKObjectType> = [
        HKQuantityType(.heartRate),
        HKQuantityType(.activeEnergyBurned),
        HKQuantityType(.distanceWalkingRunning),
        HKQuantityType(.stepCount),
        HKQuantityType(.runningSpeed),
        HKQuantityType(.runningPower),
        HKQuantityType(.runningStrideLength),
        HKQuantityType(.runningGroundContactTime),
        HKQuantityType(.runningVerticalOscillation),
        HKQuantityType.workoutType(),
        HKSeriesType.workoutRoute(),
    ]
}
