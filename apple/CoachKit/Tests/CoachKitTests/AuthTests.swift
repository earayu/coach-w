import Foundation
import Testing

@testable import CoachKit

private let base = "https://coach.example.com"
private let t0 = Date(timeIntervalSince1970: 1_900_000_000)

private func session(_ n: Int = 1, expiresAt: Date = t0.addingTimeInterval(900)) -> AuthSession {
    AuthSession(
        accessToken: "access-\(n)", refreshToken: "refresh-\(n)", expiresAt: expiresAt,
        userID: "user-1", athleteID: "11111111-2222-3333-4444-555555555555"
    )
}

private func tokens(_ n: Int, expiresIn: Int = 900, extra: String = "") -> Data {
    Data("""
    {"token_type":"Bearer","access_token":"access-\(n)","expires_in":\(expiresIn),"refresh_token":"refresh-\(n)",
     "refresh_expires_in":2592000,"user":{"id":"user-1","athlete_id":"11111111-2222-3333-4444-555555555555",
     "handle":null,"display_name":"Runner","is_public":false,"privacy_trim_m":200}\(extra)}
    """.utf8)
}

private func json(_ request: URLRequest) throws -> [String: Any] {
    let body = try #require(request.httpBody)
    return try #require(try JSONSerialization.jsonObject(with: body) as? [String: Any])
}

/// A scripted server: counts calls per path, answers refreshes after a delay so concurrent
/// callers really overlap, and checks the bearer token on everything else.
private actor FakeServer: HTTPTransport {
    var refreshCalls = 0
    var apiCalls = 0
    var refreshTokensSeen: [String] = []
    var acceptedToken = "access-2"
    var refreshStatus = 200
    var refreshFailsWithNetwork = false
    var nextPair = 2

    func configure(acceptedToken: String? = nil, refreshStatus: Int? = nil, networkFailure: Bool? = nil) {
        if let acceptedToken { self.acceptedToken = acceptedToken }
        if let refreshStatus { self.refreshStatus = refreshStatus }
        if let networkFailure { refreshFailsWithNetwork = networkFailure }
    }

    nonisolated func send(_ request: URLRequest) async throws -> (Data, Int) {
        try await handle(request)
    }

    private func handle(_ request: URLRequest) async throws -> (Data, Int) {
        if request.url?.path == "/v1/auth/refresh" {
            refreshCalls += 1
            let body = try JSONSerialization.jsonObject(with: request.httpBody ?? Data()) as? [String: String]
            refreshTokensSeen.append(body?["refresh_token"] ?? "")
            try await Task.sleep(for: .milliseconds(50))
            if refreshFailsWithNetwork { throw URLError(.notConnectedToInternet) }
            guard refreshStatus == 200 else { return (Data(#"{"detail":"invalid or expired refresh token"}"#.utf8), refreshStatus) }
            let n = nextPair
            nextPair += 1
            acceptedToken = "access-\(n)"
            return (tokens(n), 200)
        }
        apiCalls += 1
        let header = request.value(forHTTPHeaderField: "Authorization")
        if let header {
            return header == "Bearer \(acceptedToken)" ? (Data("{}".utf8), 200) : (Data(), 401)
        }
        return request.value(forHTTPHeaderField: "X-Invite-Code") != nil ? (Data("{}".utf8), 200) : (Data(), 401)
    }
}

private final class Clock: @unchecked Sendable {
    private let lock = NSLock()
    private var value: Date
    init(_ date: Date) { value = date }
    var now: Date { lock.withLock { value } }
    func advance(_ seconds: TimeInterval) { lock.withLock { value = value.addingTimeInterval(seconds) } }
}

private final class Changes: @unchecked Sendable {
    private let lock = NSLock()
    private var seen: [(AuthSession?, Int)] = []
    func record(_ session: AuthSession?, _ n: Int) { lock.withLock { seen.append((session, n)) } }
    var all: [(AuthSession?, Int)] { lock.withLock { seen } }
}

private func dashboard(_ credentials: AuthCredentials) throws -> URLRequest {
    try DashboardAPI.request(base: base, credentials: credentials)
}

// MARK: Credentials and headers

@Test func sessionWinsOverInviteCode() {
    let legacy = LegacyCredentials(inviteCode: " code-1\n", athleteID: "a-1")
    #expect(AuthCredentials.choose(session: session(), legacy: legacy) == .bearer(accessToken: "access-1", athleteID: session().athleteID))
    #expect(AuthCredentials.choose(session: nil, legacy: legacy) == .legacy(LegacyCredentials(inviteCode: "code-1", athleteID: "a-1")))
    #expect(AuthCredentials.choose(session: nil, legacy: LegacyCredentials(inviteCode: "  ", athleteID: "a-1")) == .none)
    #expect(AuthCredentials.choose(session: nil, legacy: nil) == .none)
}

@Test func bearerRequestsCarryNoInviteCode() throws {
    let request = try dashboard(.bearer(accessToken: "tok", athleteID: "a-1"))
    #expect(request.value(forHTTPHeaderField: "Authorization") == "Bearer tok")
    #expect(request.value(forHTTPHeaderField: ProfileAPI.inviteHeader) == nil)
    #expect(request.value(forHTTPHeaderField: ProfileAPI.athleteHeader) == nil)
    #expect(request.url?.query == "year=all")
}

@Test func legacyRequestsKeepTheInviteHeaders() throws {
    let request = try dashboard(.legacy(LegacyCredentials(inviteCode: "code-1", athleteID: "a-1")))
    #expect(request.value(forHTTPHeaderField: "Authorization") == nil)
    #expect(request.value(forHTTPHeaderField: ProfileAPI.inviteHeader) == "code-1")
    #expect(request.value(forHTTPHeaderField: ProfileAPI.athleteHeader) == "a-1")
    let profile = try ProfileAPI.getRequest(base: base, credentials: .bearer(accessToken: "tok", athleteID: "a-1"))
    #expect(profile.value(forHTTPHeaderField: "Authorization") == "Bearer tok")
    #expect(profile.value(forHTTPHeaderField: ProfileAPI.inviteHeader) == nil)
}

@Test func applyReplacesTheOtherKindOfHeaders() {
    var request = URLRequest(url: URL(string: base)!)
    AuthCredentials.legacy(LegacyCredentials(inviteCode: "code", athleteID: "a")).apply(to: &request)
    AuthCredentials.bearer(accessToken: "tok", athleteID: "a").apply(to: &request)
    #expect(request.value(forHTTPHeaderField: ProfileAPI.inviteHeader) == nil)
    #expect(request.value(forHTTPHeaderField: "Authorization") == "Bearer tok")
    AuthCredentials.none.apply(to: &request)
    #expect(request.allHTTPHeaderFields?.isEmpty ?? true)
}

@Test func runningPageUploadDropsBodyIdsWithASession() throws {
    let upload = RunningPageUpload(inviteCode: "", athleteID: "", workouts: [], triggerSync: true)
    let bearer = try json(upload.request(base: base, credentials: .bearer(accessToken: "tok", athleteID: "a-1")))
    #expect(bearer["invite_code"] as? String == "")
    #expect(bearer["athlete_id"] as? String == "")
    #expect(bearer["trigger_sync"] as? Bool == true)
    let legacyRequest = try upload.request(base: base, credentials: .legacy(LegacyCredentials(inviteCode: "code", athleteID: "a-1")))
    let legacy = try json(legacyRequest)
    #expect(legacy["invite_code"] as? String == "code")
    #expect(legacy["athlete_id"] as? String == "a-1")
    #expect(legacyRequest.url?.path == "/v1/running-page/workouts")
}

// MARK: Sign-in payloads

@Test func seedAthleteSignInCarriesTheClaim() throws {
    let request = try AuthAPI.appleSignInRequest(
        base: base, identityToken: "id-token", rawNonce: "raw-nonce", displayName: "  老板  ",
        legacy: LegacyCredentials(inviteCode: " seed-code\n", athleteID: "a-1")
    )
    #expect(request.url?.path == "/v1/auth/apple")
    #expect(request.httpMethod == "POST")
    #expect(request.value(forHTTPHeaderField: "Authorization") == nil)
    let body = try json(request)
    #expect(body["identity_token"] as? String == "id-token")
    #expect(body["nonce"] as? String == "raw-nonce")
    #expect(body["display_name"] as? String == "老板")
    #expect(body["invite_code"] as? String == "seed-code")
    #expect(body["athlete_id"] as? String == "a-1")
}

@Test func newUserSignInSendsNoInviteFields() throws {
    let body = try json(AuthAPI.appleSignInRequest(base: base, identityToken: "id-token", rawNonce: "n", displayName: ""))
    #expect(Set(body.keys) == ["identity_token", "nonce"])
    // half a claim is never sent: the server would answer 422
    let half = try json(AuthAPI.appleSignInRequest(
        base: base, identityToken: "id-token", rawNonce: "n", legacy: LegacyCredentials(inviteCode: "", athleteID: "a-1")
    ))
    #expect(half["invite_code"] == nil && half["athlete_id"] == nil)
}

@Test func signInAnswersMapToErrors() throws {
    let response = try AuthAPI.decodeSignIn(status: 200, data: tokens(1, extra: #","created":false,"claimed":true"#))
    #expect(response.claimed == true)
    let made = response.session(issuedAt: t0)
    #expect(made.accessToken == "access-1")
    #expect(made.refreshToken == "refresh-1")
    #expect(made.expiresAt == t0.addingTimeInterval(900))
    #expect(made.refreshExpiresAt == t0.addingTimeInterval(2_592_000))
    #expect(made.athleteID == "11111111-2222-3333-4444-555555555555")
    #expect(made.userID == "user-1")
    #expect(throws: AuthError.appleIDTaken) { try AuthAPI.decodeSignIn(status: 409, data: Data()) }
    #expect(throws: AuthError.claimRefused) { try AuthAPI.decodeSignIn(status: 403, data: Data()) }
    #expect(throws: AuthError.appleTokenRejected) { try AuthAPI.decodeSignIn(status: 401, data: Data()) }
    #expect(throws: AuthError.unavailable) { try AuthAPI.decodeSignIn(status: 503, data: Data()) }
    #expect(throws: AuthError.badResponse) { try AuthAPI.decodeSignIn(status: 200, data: Data("{}".utf8)) }
    #expect(throws: AuthError.signedOut) { try AuthAPI.decodeRefresh(status: 401, data: Data()) }
}

@Test func userWithoutIdStillMakesASession() throws {
    // the server's `user` has no `id` today; the account is then known by its athlete
    let data = Data(#"{"token_type":"Bearer","access_token":"a","expires_in":60,"refresh_token":"r","refresh_expires_in":10,"user":{"athlete_id":"ath"}}"#.utf8)
    let made = try AuthAPI.decodeSignIn(status: 200, data: data).session(issuedAt: t0)
    #expect(made.userID == nil)
    #expect(made.accountID == "ath")
}

@Test func nonceIsRandomAndHashedAsHex() {
    let a = AuthNonce.random(), b = AuthNonce.random()
    #expect(a.count == 32)
    #expect(a != b)
    #expect(a.allSatisfy { AuthNonce.charset.contains($0) })
    // the server compares hashlib.sha256(raw).hexdigest()
    #expect(AuthNonce.sha256("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
}

@Test func logoutAndDeleteRequests() throws {
    let logout = try AuthAPI.logoutRequest(base: base, refreshToken: "refresh-1")
    #expect(logout.url?.path == "/v1/auth/logout")
    #expect(try json(logout)["refresh_token"] as? String == "refresh-1")
    let delete = try AuthAPI.deleteAccountRequest(base: base, credentials: .bearer(accessToken: "tok", athleteID: "a"))
    #expect(delete.httpMethod == "DELETE")
    #expect(delete.url?.path == "/v1/me")
    #expect(delete.value(forHTTPHeaderField: "Authorization") == "Bearer tok")
    // an invite code can never delete an account
    #expect(throws: AuthError.signedOut) {
        try AuthAPI.deleteAccountRequest(base: base, credentials: .legacy(LegacyCredentials(inviteCode: "c", athleteID: "a")))
    }
    #expect(throws: Never.self) { try AuthAPI.checkDeleted(status: 204) }
    #expect(throws: AuthError.signedOut) { try AuthAPI.checkDeleted(status: 401) }
    #expect(throws: AuthError.server(500)) { try AuthAPI.checkDeleted(status: 500) }
}

// MARK: Session manager

@Test func storedSessionIsLoadedAndClearedOnSignOut() async {
    let storage = InMemoryAuthSessionStorage(session())
    let changes = Changes()
    let manager = AuthSessionManager(storage: storage, transport: FakeServer(), base: base, now: { t0 }) { changes.record($0, $1) }
    #expect(await manager.current == session())
    await manager.clear()
    #expect(await manager.current == nil)
    #expect(storage.load() == nil)
    #expect(changes.all.count == 1 && changes.all[0].0 == nil)
}

@Test func expiringTokenRefreshesOnceForManyRequests() async throws {
    let server = FakeServer()
    let clock = Clock(t0)
    let storage = InMemoryAuthSessionStorage(session(expiresAt: t0.addingTimeInterval(30)))
    let manager = AuthSessionManager(storage: storage, transport: server, base: base, now: { clock.now })

    let statuses = try await withThrowingTaskGroup(of: Int.self) { group in
        for _ in 0..<12 {
            group.addTask { try await manager.perform(legacy: nil, dashboard).1 }
        }
        return try await group.reduce(into: [Int]()) { $0.append($1) }
    }
    #expect(statuses == Array(repeating: 200, count: 12))
    #expect(await server.refreshCalls == 1)
    #expect(await server.refreshTokensSeen == ["refresh-1"])
    #expect(storage.load()?.accessToken == "access-2")
    #expect(storage.load()?.refreshToken == "refresh-2")
}

@Test func concurrent401sShareOneRefreshAndRetry() async throws {
    let server = FakeServer()
    // the token looks fresh to the phone but the server no longer takes it
    let storage = InMemoryAuthSessionStorage(session())
    let changes = Changes()
    let manager = AuthSessionManager(storage: storage, transport: server, base: base, now: { t0 }) { changes.record($0, $1) }

    let statuses = try await withThrowingTaskGroup(of: Int.self) { group in
        for _ in 0..<10 {
            group.addTask { try await manager.perform(legacy: nil, dashboard).1 }
        }
        return try await group.reduce(into: [Int]()) { $0.append($1) }
    }
    #expect(statuses.allSatisfy { $0 == 200 })
    #expect(await server.refreshCalls == 1)
    #expect(await manager.current?.accessToken == "access-2")
    #expect(changes.all.map(\.1) == [1])
    // a later 401 for the old token sends nothing: the session already moved on
    #expect(try await manager.refresh(after: "access-1")?.accessToken == "access-2")
    #expect(await server.refreshCalls == 1)
}

@Test func refusedRefreshSignsOutCleanly() async throws {
    let server = FakeServer()
    await server.configure(acceptedToken: "never", refreshStatus: 401)
    let storage = InMemoryAuthSessionStorage(session())
    let changes = Changes()
    let manager = AuthSessionManager(storage: storage, transport: server, base: base, now: { t0 }) { changes.record($0, $1) }

    let statuses = try await withThrowingTaskGroup(of: Int.self) { group in
        for _ in 0..<5 {
            group.addTask { try await manager.perform(legacy: nil, dashboard).1 }
        }
        return try await group.reduce(into: [Int]()) { $0.append($1) }
    }
    #expect(statuses.allSatisfy { $0 == 401 })
    #expect(await server.refreshCalls == 1)
    #expect(await manager.current == nil)
    #expect(storage.load() == nil)
    #expect(changes.all.count == 1 && changes.all[0].0 == nil)
    await #expect(throws: Never.self) { _ = try await manager.refresh(after: nil) }
    #expect(await manager.validSession() == nil)
}

@Test func networkFailureKeepsTheSession() async throws {
    let server = FakeServer()
    await server.configure(networkFailure: true)
    let clock = Clock(t0)
    let storage = InMemoryAuthSessionStorage(session(expiresAt: t0.addingTimeInterval(10)))
    let manager = AuthSessionManager(storage: storage, transport: server, base: base, now: { clock.now })

    // the stale session goes out; nothing is thrown away while offline
    #expect(await manager.validSession()?.accessToken == "access-1")
    #expect(storage.load()?.refreshToken == "refresh-1")
    await #expect(throws: URLError.self) { try await manager.refresh(after: nil) }
    #expect(await manager.current != nil)

    await server.configure(networkFailure: false)
    #expect(await manager.validSession()?.accessToken == "access-2")
}

@Test func signInDuringARefreshWins() async throws {
    let server = FakeServer()
    let storage = InMemoryAuthSessionStorage(session(expiresAt: t0))
    let manager = AuthSessionManager(storage: storage, transport: server, base: base, now: { t0 })
    let refresh = Task { try await manager.refresh(after: nil) }
    try await Task.sleep(for: .milliseconds(10))
    let other = AuthSession(accessToken: "other", refreshToken: "other-r", expiresAt: t0.addingTimeInterval(900), athleteID: "b")
    await manager.install(other)
    _ = try? await refresh.value
    #expect(await manager.current == other)
    #expect(storage.load() == other)
}

@Test func signOutDuringARefreshStaysSignedOut() async throws {
    let server = FakeServer()
    let storage = InMemoryAuthSessionStorage(session(expiresAt: t0))
    let manager = AuthSessionManager(storage: storage, transport: server, base: base, now: { t0 })
    let refresh = Task { try await manager.refresh(after: nil) }
    try await Task.sleep(for: .milliseconds(10))
    await manager.clear()
    _ = try? await refresh.value
    #expect(await manager.current == nil)
    #expect(storage.load() == nil)
}

@Test func legacyRequestsNeverRefresh() async throws {
    let server = FakeServer()
    let manager = AuthSessionManager(storage: InMemoryAuthSessionStorage(), transport: server, base: base, now: { t0 })
    let ok = try await manager.perform(legacy: LegacyCredentials(inviteCode: "code", athleteID: "a"), dashboard)
    #expect(ok.1 == 200)
    let none = try await manager.perform(legacy: nil, dashboard)
    #expect(none.1 == 401)
    #expect(await server.refreshCalls == 0)
}

// MARK: Account switch hygiene

@Test func signedInCacheOwnerIsPerAccountNotPerToken() {
    let site = URL(string: base)!
    let a = DashboardCacheOwner.signedIn(site: site, session: session(1))
    let refreshed = DashboardCacheOwner.signedIn(site: site, session: session(2))
    #expect(a == refreshed)
    var other = session(1)
    other.userID = "user-2"
    #expect(a != DashboardCacheOwner.signedIn(site: site, session: other))
    #expect(a != DashboardCacheOwner(site: site, athleteID: session().athleteID, inviteCode: "code"))
    #expect(!a.isEmpty)
}

@Test func cacheIsGoneAfterSignOutClear() throws {
    let cache = DashboardCache(directory: FileManager.default.temporaryDirectory.appending(path: "auth-cache-\(UUID().uuidString)"))
    let owner = DashboardCacheOwner.signedIn(site: URL(string: base)!, session: session())
    try cache.write(Data(#"{"summary":{}}"#.utf8), for: owner)
    #expect(cache.read(for: owner) != nil)
    cache.clear()
    #expect(!FileManager.default.fileExists(atPath: cache.fileURL.path))
    #expect(cache.read(for: owner) == nil)
}

// MARK: Web view contract

@Test func bearerAuthScriptInjectsTokenNotInvite() throws {
    let origin = URL(string: "https://coach.example.com/app/dashboard")!
    let script = try #require(DashboardBridge.authScript(credentials: .bearer(accessToken: "tok-1", athleteID: "a-1"), origin: origin))
    #expect(script.contains(#"accessToken: "tok-1""#))
    #expect(script.contains(#"athleteId: "a-1""#))
    #expect(!script.contains("inviteCode"))
    #expect(script.contains(#"window.location.origin !== "https:\/\/coach.example.com""#))
    let legacy = try #require(DashboardBridge.authScript(credentials: .legacy(LegacyCredentials(inviteCode: "code", athleteID: "a-1")), origin: origin))
    #expect(legacy.contains(#"inviteCode: "code""#))
    #expect(!legacy.contains("accessToken"))
    #expect(DashboardBridge.authScript(credentials: .none, origin: origin) == nil)
}

@Test func setAuthScriptCallsThePageHookSafely() {
    let script = DashboardBridge.setAuthScript(accessToken: "</script><b>", athleteID: "a-1", origin: URL(string: base)!)
    #expect(script.contains("window.__COACHW_SET_AUTH__(auth)"))
    #expect(script.contains(#"typeof window.__COACHW_SET_AUTH__ === "function""#))
    #expect(script.contains("coachw:auth"))
    #expect(!script.contains("</script>"))
}

@Test func setAuthScriptCallsTheHookOrFiresTheEventNeverBoth() throws {
    let script = DashboardBridge.setAuthScript(accessToken: "t", athleteID: "a-1", origin: URL(string: base)!)
    let hook = try #require(script.range(of: "window.__COACHW_SET_AUTH__(auth);"))
    let otherwise = try #require(script.range(of: "} else {"))
    let event = try #require(script.range(of: "window.dispatchEvent("))
    // the event only sits in the else branch, after the hook call
    #expect(hook.upperBound <= otherwise.lowerBound)
    #expect(otherwise.upperBound <= event.lowerBound)
    #expect(script.components(separatedBy: "dispatchEvent(").count == 2)
    #expect(script.components(separatedBy: "__COACHW_SET_AUTH__(auth)").count == 2)
}

// MARK: Delivering a refreshed sign-in to the page

@Test func refreshedSignInWaitsForAPageStillLoading() {
    var delivery = BootDataDelivery()
    let first = DashboardBridge.setAuthScript(accessToken: "access-2", athleteID: "a-1", origin: URL(string: base)!)
    let second = DashboardBridge.setAuthScript(accessToken: "access-3", athleteID: "a-1", origin: URL(string: base)!)
    #expect(delivery.update(first) == nil)
    #expect(delivery.update(second) == nil)
    // only the newest token reaches the page, once, when it has loaded
    #expect(delivery.pageLoaded() == second)
    #expect(delivery.pending == nil)
    let third = DashboardBridge.setAuthScript(accessToken: "access-4", athleteID: "a-1", origin: URL(string: base)!)
    #expect(delivery.update(third) == third)
}

// MARK: Session transitions (passive sign-out vs. claim)

@Test func sessionTransitionsTellAnEndedAccountFromAClaim() {
    let a = session(1)
    let refreshed = session(2)
    let other = AuthSession(
        accessToken: "access-9", refreshToken: "refresh-9", expiresAt: t0.addingTimeInterval(900),
        userID: "user-2", athleteID: "99999999-2222-3333-4444-555555555555"
    )
    // a seed athlete (no session) binding Apple: same person, nothing is wiped
    #expect(AuthSessionTransition.between(nil, a) == .signedIn)
    #expect(!AuthSessionTransition.between(nil, a).endsAccount)
    #expect(AuthSessionTransition.between(a, refreshed) == .refreshed)
    #expect(!AuthSessionTransition.between(a, refreshed).endsAccount)
    #expect(AuthSessionTransition.between(a, a) == .unchanged)
    #expect(AuthSessionTransition.between(nil, nil) == .unchanged)
    // manual sign-out, deletion or a refused refresh all end the account
    #expect(AuthSessionTransition.between(a, nil) == .signedOut)
    #expect(AuthSessionTransition.between(a, nil).endsAccount)
    #expect(AuthSessionTransition.between(a, other) == .switchedAccount)
    #expect(AuthSessionTransition.between(a, other).endsAccount)
}

@Test func refusedRefreshIsAnEndedAccount() async throws {
    let server = FakeServer()
    await server.configure(refreshStatus: 401)
    let start = session(1, expiresAt: t0.addingTimeInterval(30))
    let changes = Changes()
    let manager = AuthSessionManager(
        storage: InMemoryAuthSessionStorage(start), transport: server, base: base, now: { t0 }
    ) { changes.record($0, $1) }
    #expect(await manager.validSession() == nil)
    let notice = try #require(changes.all.last)
    #expect(notice.0 == nil)
    #expect(AuthSessionTransition.between(start, notice.0).endsAccount)
}

// MARK: Keeping the token fresh

@Test func overdueTokenRefreshesAtOnce() {
    // cold start after the token ran out, or inside the leeway: no wait
    #expect(SessionFreshness.delay(expiresAt: t0.addingTimeInterval(-3600), now: t0) == 0)
    #expect(SessionFreshness.delay(expiresAt: t0.addingTimeInterval(30), now: t0) == 0)
    #expect(SessionFreshness.delay(expiresAt: t0.addingTimeInterval(AuthSession.refreshLeeway), now: t0) == 0)
    // otherwise shortly before expiry, never a floor of 30 s
    #expect(SessionFreshness.delay(expiresAt: t0.addingTimeInterval(900), now: t0) == 900 - AuthSession.refreshLeeway)
    #expect(SessionFreshness.delay(expiresAt: t0.addingTimeInterval(70), now: t0) == 10)
}

@Test func refreshThatDidNotMoveTheExpiryBacksOff() {
    let expired = t0.addingTimeInterval(-10)
    // offline: the refresh left the expiry where it was
    #expect(SessionFreshness.delay(expiresAt: expired, now: t0, attemptedFor: expired) == SessionFreshness.retryDelay)
    // it worked: the next refresh is due shortly before the new expiry
    let renewed = t0.addingTimeInterval(900)
    #expect(SessionFreshness.delay(expiresAt: renewed, now: t0, attemptedFor: expired) == 900 - AuthSession.refreshLeeway)
}
