import Foundation
import Testing

@testable import CoachKit

// Synthetic runs only; the coordinates are an arbitrary spot, not anyone's route.
private let shanghai = TimeZone(identifier: "Asia/Shanghai")!
// 2026-12-29 23:30:00 UTC = 2026-12-30 07:30:00 +0800
private let start = Date(timeIntervalSince1970: 1_798_587_000)

private func makeRun(
    id: String = "6F1C2B9E-0000-4000-8000-000000000001",
    start: Date = start,
    duration: TimeInterval = 2112,
    distanceM: Double = 6520.5,
    isIndoor: Bool = false,
    avgHeartRate: Double? = 154,
    elevationUpM: Double? = 42,
    route: [RunningPageRun.Point] = [.init(latitude: 10, longitude: 20), .init(latitude: 10.001, longitude: 20.001)],
    timeZone: TimeZone = shanghai
) -> RunningPageRun {
    RunningPageRun(
        id: id, start: start, end: start.addingTimeInterval(duration), duration: duration,
        distanceM: distanceM, isIndoor: isIndoor, avgHeartRate: avgHeartRate,
        elevationUpM: elevationUpM, route: route, timeZone: timeZone
    )
}

private func json(_ value: some Encodable) throws -> [String: Any] {
    let data = try JSONEncoder().encode(value)
    return try #require(JSONSerialization.jsonObject(with: data) as? [String: Any])
}

@Test func outdoorRunMatchesHealthAutoExportV2() throws {
    let workout = try #require(RunningPageWorkout(run: makeRun()))
    let object = try json(workout)
    #expect(object["id"] as? String == "6F1C2B9E-0000-4000-8000-000000000001")
    #expect(object["name"] as? String == "Outdoor Run")
    #expect(object["start"] as? String == "2026-12-30 07:30:00 +0800")
    #expect(object["end"] as? String == "2026-12-30 08:05:12 +0800")
    #expect(object["duration"] as? Double == 2112)
    #expect(object["isIndoor"] as? Bool == false)
    let distance = try #require(object["distance"] as? [String: Any])
    #expect(distance["qty"] as? Double == 6520.5)
    #expect(distance["units"] as? String == "m")
    let hr = try #require(object["avgHeartRate"] as? [String: Any])
    #expect(hr["qty"] as? Double == 154)
    #expect(hr["units"] as? String == "bpm")
    let up = try #require(object["elevationUp"] as? [String: Any])
    #expect(up["qty"] as? Double == 42)
    #expect(up["units"] as? String == "m")
    let route = try #require(object["route"] as? [[String: Any]])
    #expect(route.count == 2)
    #expect(route[1]["latitude"] as? Double == 10.001)
    #expect(route[1]["longitude"] as? Double == 20.001)
    #expect(Set(object.keys) == ["id", "name", "start", "end", "duration", "distance", "isIndoor", "avgHeartRate", "elevationUp", "route"])
}

@Test func timesUseTheRunsOwnZoneAndPosixDigits() {
    #expect(RunningPageWorkout.haeTime(start, in: TimeZone(identifier: "UTC")!) == "2026-12-29 23:30:00 +0000")
    #expect(RunningPageWorkout.haeTime(start, in: TimeZone(identifier: "America/New_York")!) == "2026-12-29 18:30:00 -0500")
    #expect(RunningPageWorkout.haeTime(start, in: TimeZone(identifier: "Asia/Kolkata")!) == "2026-12-30 05:00:00 +0530")
    let workout = RunningPageWorkout(run: makeRun(timeZone: TimeZone(identifier: "Europe/London")!))
    #expect(workout?.start == "2026-12-29 23:30:00 +0000")
}

@Test func indoorRunHasNoRoute() throws {
    let workout = try #require(RunningPageWorkout(run: makeRun(isIndoor: true)))
    #expect(workout.name == "Indoor Run")
    #expect(workout.isIndoor)
    #expect(workout.route == nil)
    #expect(try json(workout)["route"] == nil)
}

@Test func missingOptionalFieldsAreOmitted() throws {
    let run = makeRun(avgHeartRate: nil, elevationUpM: nil, route: [])
    let object = try json(try #require(RunningPageWorkout(run: run)))
    #expect(object["avgHeartRate"] == nil)
    #expect(object["elevationUp"] == nil)
    #expect(object["route"] == nil)
    #expect(object["name"] as? String == "Outdoor Run")
}

@Test func implausibleOptionalValuesAreDropped() throws {
    let workout = try #require(RunningPageWorkout(run: makeRun(avgHeartRate: .nan, elevationUpM: -3)))
    #expect(workout.avgHeartRate == nil)
    #expect(workout.elevationUp == nil)
}

@Test func badRoutePointsAreDropped() throws {
    let points: [RunningPageRun.Point] = [
        .init(latitude: 10, longitude: 20), .init(latitude: .nan, longitude: 0),
        .init(latitude: 95, longitude: 0), .init(latitude: 0, longitude: 200),
    ]
    let workout = try #require(RunningPageWorkout(run: makeRun(route: points)))
    #expect(workout.route == [.init(latitude: 10, longitude: 20)])
}

@Test func runsRunningPageWouldRefuseAreSkipped() {
    #expect(RunningPageWorkout(run: makeRun(duration: 0)) == nil)
    #expect(RunningPageWorkout(run: makeRun(distanceM: 0.1)) == nil)
    #expect(RunningPageWorkout(run: makeRun(distanceM: .infinity)) == nil)
    #expect(RunningPageWorkout(run: makeRun(id: "")) == nil)
    let backwards = RunningPageRun(
        id: "x", start: start, end: start.addingTimeInterval(-1), duration: 60, distanceM: 100, isIndoor: true
    )
    #expect(RunningPageWorkout(run: backwards) == nil)
}

private func workouts(_ count: Int) -> [RunningPageWorkout] {
    (0..<count).map { i in
        RunningPageWorkout(run: makeRun(id: "run-\(i)", start: start.addingTimeInterval(Double(i) * 86_400)))!
    }
}

@Test func uploadBodyUsesServerKeys() throws {
    let upload = RunningPageUpload(inviteCode: "code", athleteID: "athlete", workouts: workouts(1), triggerSync: false)
    let object = try json(upload)
    #expect(Set(object.keys) == ["invite_code", "athlete_id", "workouts", "trigger_sync"])
    #expect(object["trigger_sync"] as? Bool == false)
    #expect((object["workouts"] as? [[String: Any]])?.first?["start"] as? String == "2026-12-30 07:30:00 +0800")
}

@Test func largeHistorySplitsIntoBatchesAndSyncsOnce() {
    let batches = RunningPageUpload.batches(workouts(61).reversed(), inviteCode: "c", athleteID: "a")
    #expect(batches.map(\.workouts.count) == [25, 25, 11])
    #expect(batches.map(\.triggerSync) == [false, false, true])
    // oldest first, nothing lost or repeated
    let ids = batches.flatMap(\.workouts).map(\.id)
    #expect(ids == (0..<61).map { "run-\($0)" })
}

@Test func smallSeriesIsOneBatchAndEmptyIsNone() {
    #expect(RunningPageUpload.batches(workouts(3), inviteCode: "c", athleteID: "a").map(\.triggerSync) == [true])
    #expect(RunningPageUpload.batches([], inviteCode: "c", athleteID: "a").isEmpty)
    #expect(RunningPageUpload.batches(workouts(4), inviteCode: "c", athleteID: "a", size: 2).count == 2)
}

@Test func ledgerSkipsWhatTheServerHas() {
    var ledger = RunningPageLedger()
    let all = workouts(3)
    #expect(ledger.pending(all).count == 3)
    ledger.markSynced(Array(all.prefix(2)))
    #expect(ledger.pending(all).map(\.id) == ["run-2"])
    ledger.markSynced(all)
    #expect(ledger.pending(all).isEmpty)
    #expect(ledger.count == 3)
}

@Test func ledgerResendsARunThatGainedItsRoute() throws {
    var ledger = RunningPageLedger()
    let bare = try #require(RunningPageWorkout(run: makeRun(route: [])))
    ledger.markSynced([bare])
    #expect(ledger.pending([bare]).isEmpty)
    let withRoute = try #require(RunningPageWorkout(run: makeRun()))
    #expect(ledger.pending([withRoute]) == [withRoute])
}

@Test func ledgerDeduplicatesWithinOneSeries() throws {
    let first = try #require(RunningPageWorkout(run: makeRun(route: [])))
    let second = try #require(RunningPageWorkout(run: makeRun()))
    #expect(RunningPageLedger().pending([first, second, first]) == [first])
    #expect(RunningPageLedger().pending([first, second]) == [second])
}

@Test func ledgerSurvivesARoundTrip() throws {
    var ledger = RunningPageLedger()
    ledger.markSynced(workouts(2))
    let restored = try JSONDecoder().decode(RunningPageLedger.self, from: JSONEncoder().encode(ledger))
    #expect(restored == ledger)
    #expect(restored.pending(workouts(2)).isEmpty)
}

private struct HAEDocument: Decodable {
    struct Payload: Decodable { let workouts: [RunningPageWorkout] }
    let data: Payload
}

/// The same file the server test uploads: what the phone sends is what the server accepts.
@Test func phoneOutputMatchesSharedFixture() throws {
    let url = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent()
        .appendingPathComponent("../../../../protocol/running_page/workouts_hae_v2.json")
        .standardized
    let fixture = try JSONDecoder().decode(HAEDocument.self, from: Data(contentsOf: url)).data.workouts
    let outdoor = RunningPageWorkout(run: makeRun())
    let indoor = RunningPageWorkout(run: makeRun(
        id: "6F1C2B9E-0000-4000-8000-000000000002", start: start.addingTimeInterval(86_400),
        duration: 1800, distanceM: 5000, isIndoor: true, avgHeartRate: nil, elevationUpM: nil
    ))
    #expect(fixture == [outdoor, indoor])
}

@Test func syncNowResumesAnUnfinishedHistoryImport() {
    #expect(RunningSyncPlan.next(isEnabled: false, historyImported: nil) == .connect)
    #expect(RunningSyncPlan.next(isEnabled: false, historyImported: true) == .connect)
    // first batches went up, a later one failed: the retry keeps importing history
    #expect(RunningSyncPlan.next(isEnabled: true, historyImported: false) == .history)
    // state saved before the flag existed
    #expect(RunningSyncPlan.next(isEnabled: true, historyImported: nil) == .history)
    #expect(RunningSyncPlan.next(isEnabled: true, historyImported: true) == .incremental)
}
