import Foundation
import Testing

@testable import CoachKit

private let origin = URL(string: "https://coach.apemind.ai")!
private let dashboard = Data(#"{"year":"all","summary":{"run_count":2},"runs":[{"id":"r1","name":"晨跑"}]}"#.utf8)

private func tempCache() -> DashboardCache {
    DashboardCache(directory: FileManager.default.temporaryDirectory.appending(path: "dashboard-cache-\(UUID().uuidString)"))
}

private func object(_ data: Data) throws -> NSDictionary {
    try #require(try JSONSerialization.jsonObject(with: data) as? NSDictionary)
}

// MARK: Cache

@Test func cacheRoundTripsForTheSameOwner() throws {
    let cache = tempCache()
    defer { cache.clear() }
    let owner = DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: "code-1")
    let savedAt = Date(timeIntervalSince1970: 1_800_000_000)
    try cache.write(dashboard, for: owner, at: savedAt)

    let entry = try #require(cache.read(for: owner))
    #expect(try object(entry.json) == object(dashboard))
    #expect(entry.savedAt == savedAt)
    #expect(cache.fileURL.lastPathComponent == "dashboard_cache.json")
}

@Test func cacheIsIsolatedPerAthleteAndInvite() throws {
    let cache = tempCache()
    defer { cache.clear() }
    let owner = DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: "code-1")
    try cache.write(dashboard, for: owner)

    #expect(cache.read(for: DashboardCacheOwner(site: origin, athleteID: "a-2", inviteCode: "code-1")) == nil)
    #expect(cache.read(for: DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: "code-2")) == nil)
    // the invite code is compared trimmed, like everywhere else
    #expect(cache.read(for: DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: " code-1\n")) != nil)

    // another server is another account too
    #expect(cache.read(for: DashboardCacheOwner(site: URL(string: "http://192.168.1.10:8000")!, athleteID: "a-1", inviteCode: "code-1")) == nil)
    // only the origin counts: a path on the same site is the same account
    #expect(cache.read(for: DashboardCacheOwner(site: URL(string: "https://coach.apemind.ai/app/dashboard")!, athleteID: "a-1", inviteCode: "code-1")) != nil)

    // a new account replaces the old one's data instead of sitting next to it
    let other = DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: "code-2")
    try cache.write(Data(#"{"summary":{},"runs":[]}"#.utf8), for: other)
    #expect(cache.read(for: owner) == nil)
    #expect(cache.read(for: other) != nil)
}

@Test func cacheKeepsOnlyAHashOfTheInviteCode() throws {
    let cache = tempCache()
    defer { cache.clear() }
    try cache.write(dashboard, for: DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: "secret-invite-42"))
    let text = String(decoding: try Data(contentsOf: cache.fileURL), as: UTF8.self)
    #expect(!text.contains("secret-invite-42"))
}

@Test func clearRemovesTheCache() throws {
    let cache = tempCache()
    let owner = DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: "code-1")
    try cache.write(dashboard, for: owner)
    cache.clear()
    #expect(cache.read(for: owner) == nil)
    #expect(!FileManager.default.fileExists(atPath: cache.fileURL.path))
}

@Test func noAccountMeansNoCache() throws {
    let cache = tempCache()
    defer { cache.clear() }
    let anonymous = DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: "  ")
    #expect(anonymous.isEmpty)
    #expect(throws: DashboardCache.Problem.noOwner) { try cache.write(dashboard, for: anonymous) }
    #expect(cache.read(for: anonymous) == nil)
}

@Test func damagedCacheIsDroppedAndNotTrusted() throws {
    let cache = tempCache()
    defer { cache.clear() }
    let owner = DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: "code-1")
    try FileManager.default.createDirectory(at: cache.fileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
    try Data("{not json".utf8).write(to: cache.fileURL)
    #expect(cache.read(for: owner) == nil)
    #expect(!FileManager.default.fileExists(atPath: cache.fileURL.path))
}

@Test func cacheRefusesWhatIsNotADashboard() {
    let cache = tempCache()
    defer { cache.clear() }
    let owner = DashboardCacheOwner(site: origin, athleteID: "a-1", inviteCode: "code-1")
    for bad in ["[]", "\"text\"", "{}", "{\"detail\":\"Not Found\"}", "nope"] {
        #expect(throws: (any Error).self) { try cache.write(Data(bad.utf8), for: owner) }
    }
    #expect(cache.read(for: owner) == nil)
}

// MARK: API

@Test func dashboardRequestCarriesCredentialsInHeadersOnly() throws {
    let request = try DashboardAPI.request(base: "https://coach.apemind.ai/", inviteCode: " code-1\n", athleteID: "a-1")
    let url = try #require(request.url)
    #expect(url.absoluteString == "https://coach.apemind.ai/v1/me/dashboard?year=all")
    #expect(!url.absoluteString.contains("code-1"))
    #expect(!url.absoluteString.contains("a-1"))
    #expect(request.value(forHTTPHeaderField: "X-Invite-Code") == "code-1")
    #expect(request.value(forHTTPHeaderField: "X-Athlete-Id") == "a-1")
    #expect(request.httpMethod == "GET")
}

@Test func dashboardRequestNeedsAValidServer() {
    #expect(throws: ProfileError.invalidBaseURL) {
        try DashboardAPI.request(base: "not a url", inviteCode: "c", athleteID: "a")
    }
}

@Test func dashboardDecodeMapsStatuses() throws {
    #expect(try object(DashboardAPI.decode(status: 200, data: dashboard)) == object(dashboard))
    #expect(throws: ProfileError.badResponse) { try DashboardAPI.decode(status: 200, data: Data("[]".utf8)) }
    #expect(throws: ProfileError.unknownInvite) { try DashboardAPI.decode(status: 401, data: Data()) }
    #expect(throws: ProfileError.otherInvite) { try DashboardAPI.decode(status: 403, data: Data()) }
    #expect(throws: ProfileError.unavailable) { try DashboardAPI.decode(status: 404, data: Data()) }
    #expect(throws: ProfileError.server(502)) { try DashboardAPI.decode(status: 502, data: Data()) }
}

// MARK: Boot data script

@Test func bootDataScriptSetsTheGlobalForTheOrigin() throws {
    let script = try #require(DashboardBridge.bootDataScript(json: dashboard, origin: origin))
    #expect(script.contains(#"window.location.origin !== "https:\/\/coach.apemind.ai""#))
    #expect(script.contains("window.__COACHW_BOOT_DATA__ = {"))
    #expect(script.contains(#""run_count":2"#))
}

@Test func bootDataScriptCannotBeBrokenOutOf() throws {
    let hostile = "\"; alert(1); //</script><script>x\u{2028}y\u{2029}&'\\"
    let json = try JSONSerialization.data(withJSONObject: ["summary": ["name": hostile], "runs": [hostile]])
    for script in [
        try #require(DashboardBridge.bootDataScript(json: json, origin: origin)),
        try #require(DashboardBridge.bootDataUpdateScript(json: json, origin: origin)),
    ] {
        #expect(!script.contains("</script>"))
        #expect(!script.contains("<script>"))
        #expect(!script.contains("\u{2028}"))
        #expect(!script.contains("\u{2029}"))
        #expect(!script.contains("&"))
        // the quote only appears escaped, so it cannot close the string it is in
        #expect(script.contains(#"\"; alert(1);"#))
        #expect(!script.contains(#"""; alert(1);"#))
    }
}

@Test func bootDataLiteralRoundTripsAsJSON() throws {
    let tricky = try JSONSerialization.data(withJSONObject: [
        "summary": ["a": "</script>", "b": "x\u{2028}y", "c": "&<>", "d": "引号\"\\"],
        "runs": [1, 2.5, true, NSNull()],
    ] as [String: Any])
    let literal = try #require(DashboardBridge.jsJSONLiteral(tricky))
    // the escapes are JSON escapes too: the literal is still the same JSON
    #expect(try object(Data(literal.utf8)) == object(tricky))
}

@Test func bootDataScriptRefusesNonObjects() {
    for bad in ["[1,2]", "\"x\"", "42", "alert(1)", ""] {
        #expect(DashboardBridge.bootDataScript(json: Data(bad.utf8), origin: origin) == nil)
        #expect(DashboardBridge.bootDataUpdateScript(json: Data(bad.utf8), origin: origin) == nil)
    }
}

@Test func bootDataUpdateFiresTheEvent() throws {
    let script = try #require(DashboardBridge.bootDataUpdateScript(json: dashboard, origin: origin))
    #expect(script.contains(#"new CustomEvent("coachw:boot-data""#))
    #expect(script.contains("window.__COACHW_BOOT_DATA__ = data"))
}

@Test func preparedBootDataMatchesTheSingleScripts() throws {
    let prepared = try #require(DashboardBridge.prepareBootData(json: dashboard, origin: origin))
    #expect(prepared.bootScript == DashboardBridge.bootDataScript(json: dashboard, origin: origin))
    #expect(prepared.updateScript == DashboardBridge.bootDataUpdateScript(json: dashboard, origin: origin))
    #expect(DashboardBridge.prepareBootData(json: Data("[]".utf8), origin: origin) == nil)
}

// MARK: Delivery to an open page

@Test func updateBeforeFirstLoadIsSentWhenTheLoadFinishes() {
    var delivery = BootDataDelivery()
    // fresh data arrives after document start but before didFinish
    #expect(delivery.update("old") == nil)
    #expect(delivery.update("new") == nil)
    #expect(delivery.pageLoaded() == "new")
    // sent once: a later reload has nothing waiting
    #expect(delivery.pageLoaded() == nil)
}

@Test func updateAfterFirstLoadGoesOutAtOnce() {
    var delivery = BootDataDelivery()
    #expect(delivery.pageLoaded() == nil)
    #expect(delivery.update("fresh") == "fresh")
    #expect(delivery.pending == nil)
}
