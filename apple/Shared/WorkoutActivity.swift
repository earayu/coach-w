import CoachKit
import HealthKit

/// Activities offered in the UI, and how each maps to HealthKit and the wire protocol.
///
/// This is a data table, not coaching logic: coaching differences live in server-side profiles.
enum WorkoutActivity: String, CaseIterable, Identifiable, Sendable {
    case running
    case cycling

    var id: String { rawValue }

    /// Name sent as `activity` in metrics frames (docs/spec.md 6.3).
    var wireName: String { rawValue }

    var title: String {
        switch self {
        case .running: "跑步"
        case .cycling: "骑行"
        }
    }

    var symbol: String {
        switch self {
        case .running: "figure.run"
        case .cycling: "figure.outdoor.cycle"
        }
    }

    /// Concise display tagline shown on the iOS activity selector cards.
    var subtitle: String {
        switch self {
        case .running: "配速 · 跑姿 · 语音陪跑"
        case .cycling: "时速播报 · 安全优先"
        }
    }

    /// Compact subtitle for Apple Watch workout cards.
    var watchSubtitle: String {
        switch self {
        case .running: "配速 · 跑姿"
        case .cycling: "时速 · 骑行"
        }
    }

    var speedTitle: String { readsSpeedAsPace ? "配速" : "速度" }
    var averageSpeedTitle: String { readsSpeedAsPace ? "平均配速" : "平均速度" }
    var speedUnit: String { readsSpeedAsPace ? "/km" : "km/h" }
    var cadenceTitle: String { readsSpeedAsPace ? "步频" : "踏频" }

    var healthKitType: HKWorkoutActivityType {
        switch self {
        case .running: .running
        case .cycling: .cycling
        }
    }

    /// Whether cadence should be derived from the step count (on foot) rather than a sensor.
    var derivesCadenceFromSteps: Bool { self == .running }

    /// Whether speed reads as pace per km (on foot) or km/h (on wheels), as in the server profiles.
    var readsSpeedAsPace: Bool { self == .running }

    /// Cadence unit for display: steps on foot, crank revolutions on a bike.
    var cadenceUnit: String { readsSpeedAsPace ? "spm" : "rpm" }

    /// How the phone's offline announcements pace themselves (docs/spec.md 7.4). Mirrors the
    /// server profiles' split lengths; coaching itself stays on the server.
    var offlineCoach: LocalCoach.Config {
        switch self {
        case .running: LocalCoach.Config(splitKm: 1)
        case .cycling: LocalCoach.Config(splitKm: 5)
        }
    }

    /// Activity of a record or frame. Names the app no longer offers (walking, hiking and other
    /// in records saved before COCH-24) read as running: on foot, pace per km.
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

    private static let legacyTitles = ["walking": "步行", "hiking": "徒步", "other": "其他"]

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
        HKQuantityType(.distanceCycling),
        HKQuantityType(.stepCount),
        HKQuantityType(.runningSpeed),
        HKQuantityType(.runningPower),
        HKQuantityType(.runningStrideLength),
        HKQuantityType(.runningGroundContactTime),
        HKQuantityType(.runningVerticalOscillation),
        HKQuantityType(.cyclingSpeed),
        HKQuantityType(.cyclingPower),
        HKQuantityType(.cyclingCadence),
        HKQuantityType.workoutType(),
        HKSeriesType.workoutRoute(),
    ]
}
