import CryptoKit
import Foundation

// Sign in with Apple accounts on the phone (COCH-41), against the server contract of COCH-39
// (`server/src/coachw/api/auth.py`, `deps.py`):
//
// - `POST /v1/auth/apple` `{identity_token, nonce?, display_name?, invite_code?, athlete_id?}`
//   → an access token, a refresh token and the user. A seed athlete sends their invite code and
//   athlete id once so the server moves their runs to the new account.
// - `POST /v1/auth/refresh` `{refresh_token}` → a new pair. The old refresh token stops working at
//   once, and presenting it again revokes the session, so only one refresh may be in flight.
// - `POST /v1/auth/logout` `{refresh_token}` → 204.
// - `DELETE /v1/me` (Bearer only) → 204: the account and everything stored for it are gone.
//
// Every athlete endpoint takes `Authorization: Bearer <access token>` first and still accepts the
// invite code + athlete id the installed builds send. Nothing here logs a token.

/// A signed-in session, kept in the Keychain by the app.
public struct AuthSession: Codable, Sendable, Equatable {
    public var accessToken: String
    public var refreshToken: String
    /// When the access token stops working (the server's `expires_in` from when it was issued).
    public var expiresAt: Date
    /// When the refresh token stops working; nil when the server did not say.
    public var refreshExpiresAt: Date?
    /// The account id, when the server sends it.
    public var userID: String?
    /// The athlete the server stores on the account: the one every request now speaks for.
    public var athleteID: String

    public init(
        accessToken: String, refreshToken: String, expiresAt: Date, refreshExpiresAt: Date? = nil,
        userID: String? = nil, athleteID: String
    ) {
        self.accessToken = accessToken
        self.refreshToken = refreshToken
        self.expiresAt = expiresAt
        self.refreshExpiresAt = refreshExpiresAt
        self.userID = userID
        self.athleteID = athleteID
    }

    /// Refresh this long before the access token expires, so a request never leaves with a token
    /// that dies on the way.
    public static let refreshLeeway: TimeInterval = 60

    public func needsRefresh(at now: Date, leeway: TimeInterval = refreshLeeway) -> Bool {
        now.addingTimeInterval(leeway) >= expiresAt
    }

    /// Identifies the account (not the token): stays the same across refreshes.
    public var accountID: String { userID ?? athleteID }
}

/// The installed builds' way in: the invite code and this install's athlete id.
public struct LegacyCredentials: Equatable, Sendable {
    public let inviteCode: String
    public let athleteID: String

    public init(inviteCode: String, athleteID: String) {
        self.inviteCode = inviteCode.trimmedForSettings
        self.athleteID = athleteID.trimmedForSettings
    }

    public var isUsable: Bool { !inviteCode.isEmpty && !athleteID.isEmpty }
}

/// What a request carries to say who is asking.
public enum AuthCredentials: Equatable, Sendable {
    /// Signed in with Apple.
    case bearer(accessToken: String, athleteID: String)
    /// An athlete who has not signed in yet.
    case legacy(LegacyCredentials)
    case none

    /// A session wins over an invite code, as on the server; an invite code that cannot be sent
    /// counts as nothing.
    public static func choose(session: AuthSession?, legacy: LegacyCredentials?) -> AuthCredentials {
        if let session { return .bearer(accessToken: session.accessToken, athleteID: session.athleteID) }
        if let legacy, legacy.isUsable { return .legacy(legacy) }
        return .none
    }

    public var athleteID: String? {
        switch self {
        case .bearer(_, let athlete): athlete
        case .legacy(let legacy): legacy.athleteID
        case .none: nil
        }
    }

    public var accessToken: String? {
        if case .bearer(let token, _) = self { return token }
        return nil
    }

    /// For the endpoints that read the invite code from the body (`/v1/session`,
    /// `/v1/providers`, running_page uploads). Empty with a session: the server ignores the body
    /// then and the invite code never leaves the phone.
    public var bodyInviteCode: String {
        if case .legacy(let legacy) = self { return legacy.inviteCode }
        return ""
    }

    public var bodyAthleteID: String {
        if case .legacy(let legacy) = self { return legacy.athleteID }
        return ""
    }

    /// Sets the headers for these credentials and drops any for the other kind.
    public func apply(to request: inout URLRequest) {
        request.setValue(nil, forHTTPHeaderField: AuthAPI.authorizationHeader)
        request.setValue(nil, forHTTPHeaderField: ProfileAPI.inviteHeader)
        request.setValue(nil, forHTTPHeaderField: ProfileAPI.athleteHeader)
        switch self {
        case .bearer(let token, _):
            request.setValue("Bearer \(token)", forHTTPHeaderField: AuthAPI.authorizationHeader)
        case .legacy(let legacy):
            request.setValue(legacy.inviteCode, forHTTPHeaderField: ProfileAPI.inviteHeader)
            request.setValue(legacy.athleteID, forHTTPHeaderField: ProfileAPI.athleteHeader)
        case .none:
            break
        }
    }
}

/// The user in a sign-in or refresh answer.
public struct AuthUser: Decodable, Sendable, Equatable {
    public let id: String?
    public let athleteId: String
    public let handle: String?
    public let displayName: String?
    public let isPublic: Bool?
    public let privacyTrimM: Int?
}

/// `POST /v1/auth/apple` and `POST /v1/auth/refresh` answers.
public struct AuthTokenResponse: Decodable, Sendable, Equatable {
    public let tokenType: String
    public let accessToken: String
    public let expiresIn: Double
    public let refreshToken: String
    public let refreshExpiresIn: Double?
    public let user: AuthUser
    /// Sign-in only: a new account was made.
    public let created: Bool?
    /// Sign-in only: the seed athlete's runs moved to this account.
    public let claimed: Bool?

    public func session(issuedAt now: Date) -> AuthSession {
        AuthSession(
            accessToken: accessToken,
            refreshToken: refreshToken,
            expiresAt: now.addingTimeInterval(max(0, expiresIn)),
            refreshExpiresAt: refreshExpiresIn.map { now.addingTimeInterval(max(0, $0)) },
            userID: user.id,
            athleteID: user.athleteId
        )
    }
}

public enum AuthError: Error, Equatable, Sendable {
    case invalidBaseURL
    /// 401 on sign-in: Apple's token did not check out (expired, wrong app, nonce mismatch).
    case appleTokenRejected
    /// 403 on sign-in: this invite code cannot claim this athlete (someone else claimed it).
    case claimRefused
    /// 409 on sign-in: this Apple ID already has another account.
    case appleIDTaken
    /// 503: sign-in is not available on the server right now.
    case unavailable
    /// The session ended (refresh refused, or the account is gone): sign in again.
    case signedOut
    case server(Int)
    case badResponse

    /// Plain words for the screen: no status codes, no server talk.
    public var message: String {
        switch self {
        case .invalidBaseURL: "暂时连不上，请稍后再试"
        case .appleTokenRejected: "Apple 登录没有完成，请再试一次"
        case .claimRefused: "这台手机上的跑步记录已经绑定了另一个 Apple 账号。数据都还在，用那个 Apple 账号登录即可看到。"
        case .appleIDTaken: "这个 Apple 账号已经绑定了其他跑步记录。这台手机上的数据不受影响，可以换一个 Apple 账号再试。"
        case .unavailable: "登录服务暂时不可用，请稍后再试"
        case .signedOut: "登录已过期，请重新登录"
        case .server: "服务暂时不可用，请稍后再试"
        case .badResponse: "服务返回的数据看不懂，请稍后再试"
        }
    }
}

/// Builds the auth requests and reads their answers; the app only runs them.
public enum AuthAPI {
    public static let authorizationHeader = "Authorization"

    struct AppleSignInBody: Encodable {
        let identityToken: String
        let nonce: String?
        let displayName: String?
        let inviteCode: String?
        let athleteId: String?

        enum CodingKeys: String, CodingKey {
            case identityToken = "identity_token"
            case nonce
            case displayName = "display_name"
            case inviteCode = "invite_code"
            case athleteId = "athlete_id"
        }
    }

    struct RefreshBody: Encodable {
        let refreshToken: String
        enum CodingKeys: String, CodingKey { case refreshToken = "refresh_token" }
    }

    /// `POST /v1/auth/apple`. `rawNonce` is the nonce whose SHA-256 went into Apple's request.
    /// With `legacy` the seed athlete's runs move to the account (both fields or neither).
    public static func appleSignInRequest(
        base: String, identityToken: String, rawNonce: String?, displayName: String = "",
        legacy: LegacyCredentials? = nil
    ) throws -> URLRequest {
        let claim = legacy?.isUsable == true ? legacy : nil
        let name = displayName.trimmedForSettings
        let body = AppleSignInBody(
            identityToken: identityToken,
            nonce: rawNonce?.isEmpty == false ? rawNonce : nil,
            displayName: name.isEmpty ? nil : String(name.prefix(200)),
            inviteCode: claim?.inviteCode,
            athleteId: claim?.athleteID
        )
        return try post(base: base, path: "v1/auth/apple", body: body)
    }

    public static func refreshRequest(base: String, refreshToken: String) throws -> URLRequest {
        try post(base: base, path: "v1/auth/refresh", body: RefreshBody(refreshToken: refreshToken))
    }

    public static func logoutRequest(base: String, refreshToken: String) throws -> URLRequest {
        try post(base: base, path: "v1/auth/logout", body: RefreshBody(refreshToken: refreshToken))
    }

    /// `DELETE /v1/me`: only a signed-in account can delete itself, never an invite code.
    public static func deleteAccountRequest(base: String, credentials: AuthCredentials) throws -> URLRequest {
        guard credentials.accessToken != nil else { throw AuthError.signedOut }
        guard let url = ServerAddress.parse(base) else { throw AuthError.invalidBaseURL }
        var request = URLRequest(url: url.appending(path: "v1/me"), timeoutInterval: 20)
        request.httpMethod = "DELETE"
        credentials.apply(to: &request)
        return request
    }

    public static func decodeSignIn(status: Int, data: Data) throws -> AuthTokenResponse {
        switch status {
        case 200: return try decodeTokens(data)
        case 401: throw AuthError.appleTokenRejected
        case 403: throw AuthError.claimRefused
        case 409: throw AuthError.appleIDTaken
        case 503: throw AuthError.unavailable
        default: throw AuthError.server(status)
        }
    }

    public static func decodeRefresh(status: Int, data: Data) throws -> AuthTokenResponse {
        switch status {
        case 200: return try decodeTokens(data)
        // 422 too: a refresh token the server cannot even read will never work again
        case 401, 422: throw AuthError.signedOut
        case 503: throw AuthError.unavailable
        default: throw AuthError.server(status)
        }
    }

    /// `DELETE /v1/me`: 204 (also when already deleted) is the only success.
    public static func checkDeleted(status: Int) throws {
        switch status {
        case 200, 204: return
        case 401: throw AuthError.signedOut
        case 503: throw AuthError.unavailable
        default: throw AuthError.server(status)
        }
    }

    static func decodeTokens(_ data: Data) throws -> AuthTokenResponse {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        guard let response = try? decoder.decode(AuthTokenResponse.self, from: data),
              response.tokenType.lowercased() == "bearer",
              !response.accessToken.isEmpty, !response.refreshToken.isEmpty, !response.user.athleteId.isEmpty
        else { throw AuthError.badResponse }
        return response
    }

    static func post(base: String, path: String, body: some Encodable) throws -> URLRequest {
        guard let url = ServerAddress.parse(base) else { throw AuthError.invalidBaseURL }
        var request = URLRequest(url: url.appending(path: path), cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.httpBody = try JSONEncoder().encode(body)
        return request
    }

    /// The name Apple hands over on the very first authorization only, as one display string.
    public static func displayName(from name: PersonNameComponents?) -> String {
        guard let name else { return "" }
        let formatted = PersonNameComponentsFormatter.localizedString(from: name, style: .default)
        return formatted.split(whereSeparator: \.isWhitespace).joined(separator: " ")
    }
}

/// The nonce of one Sign in with Apple request: the raw value goes to our server, its SHA-256
/// (hex) into Apple's request, so a token cannot be replayed into another sign-in.
public enum AuthNonce {
    static let charset = Array("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-._")

    /// `SystemRandomNumberGenerator` is the system CSPRNG on Apple platforms.
    public static func random(length: Int = 32) -> String {
        var generator = SystemRandomNumberGenerator()
        return random(length: length, using: &generator)
    }

    static func random(length: Int, using generator: inout some RandomNumberGenerator) -> String {
        String((0..<max(16, length)).map { _ in charset.randomElement(using: &generator)! })
    }

    public static func sha256(_ raw: String) -> String {
        SHA256.hash(data: Data(raw.utf8)).map { String(format: "%02x", $0) }.joined()
    }
}

// MARK: - Session manager

/// Where the session is kept: the Keychain in the app, memory in tests.
public protocol AuthSessionStorage: Sendable {
    func load() -> AuthSession?
    func save(_ session: AuthSession)
    func clear()
}

public final class InMemoryAuthSessionStorage: AuthSessionStorage, @unchecked Sendable {
    private let lock = NSLock()
    private var value: AuthSession?

    public init(_ session: AuthSession? = nil) { value = session }

    public func load() -> AuthSession? { lock.withLock { value } }
    public func save(_ session: AuthSession) { lock.withLock { value = session } }
    public func clear() { lock.withLock { value = nil } }
}

/// Sends a request and hands back the body and status.
public protocol HTTPTransport: Sendable {
    func send(_ request: URLRequest) async throws -> (Data, Int)
}

public struct URLSessionTransport: HTTPTransport {
    public init() {}

    public func send(_ request: URLRequest) async throws -> (Data, Int) {
        let (data, response) = try await URLSession.shared.data(for: request)
        return (data, (response as? HTTPURLResponse)?.statusCode ?? 0)
    }
}

/// Holds the signed-in session and keeps its access token fresh.
///
/// Refreshing is single-flight: however many requests find the token expiring, or come back
/// 401, at the same time, one `POST /v1/auth/refresh` goes out and they all wait for it. Two
/// refreshes with the same refresh token would make the server revoke the session. A refresh
/// the server refuses ends the session: the storage is cleared and `onChange` gets nil. A refresh
/// that fails for the network keeps the session for the next try.
public actor AuthSessionManager {
    /// The new session (nil: signed out) and a counter that only goes up, so a listener that
    /// hops threads can drop a late, older notice.
    public typealias ChangeHandler = @Sendable (AuthSession?, Int) -> Void

    private let storage: AuthSessionStorage
    private let transport: HTTPTransport
    private let clock: @Sendable () -> Date
    private var onChange: ChangeHandler?
    private var base: String
    private var session: AuthSession?
    private var refreshing: Task<AuthSession, Error>?
    private var changeCount = 0

    public init(
        storage: AuthSessionStorage,
        transport: HTTPTransport = URLSessionTransport(),
        base: String,
        now: @escaping @Sendable () -> Date = { Date() },
        onChange: ChangeHandler? = nil
    ) {
        self.storage = storage
        self.transport = transport
        self.base = base
        self.clock = now
        self.onChange = onChange
        self.session = storage.load()
    }

    public var current: AuthSession? { session }

    public func setBase(_ base: String) { self.base = base }

    public func setOnChange(_ handler: ChangeHandler?) { onChange = handler }

    /// A new sign-in: kept, and any refresh of the previous session no longer counts. Returns
    /// the change counter, for a caller that mirrors the session itself.
    @discardableResult
    public func install(_ new: AuthSession) -> Int {
        refreshing = nil
        session = new
        storage.save(new)
        notify()
        return changeCount
    }

    /// Forgets the session here and in storage (sign-out, deletion, refresh refused). Returns
    /// the change counter.
    @discardableResult
    public func clear() -> Int {
        refreshing = nil
        let had = session != nil
        session = nil
        storage.clear()
        if had { notify() }
        return changeCount
    }

    /// The session with an access token good for a while yet, refreshing first when it is about
    /// to expire. Nil when signed out. A refresh that failed for the network returns the session
    /// as it is: the request will tell.
    public func validSession() async -> AuthSession? {
        guard let current = session else { return nil }
        guard current.needsRefresh(at: clock()) else { return current }
        do {
            return try await refresh(after: nil)
        } catch AuthError.signedOut {
            return nil
        } catch {
            return session
        }
    }

    /// Refreshes the session, joining a refresh already under way. With `failedAccessToken` (the
    /// token a request just got 401 for) nothing is sent when the session has moved past it.
    /// Throws `AuthError.signedOut` when the server refused (the session is gone then).
    @discardableResult
    public func refresh(after failedAccessToken: String?) async throws -> AuthSession? {
        if let running = refreshing { return try await join(running) }
        guard let start = session else { return nil }
        if let failedAccessToken, failedAccessToken != start.accessToken { return start }
        let request = try AuthAPI.refreshRequest(base: base, refreshToken: start.refreshToken)
        let transport = transport, clock = clock
        let task = Task<AuthSession, Error> {
            let (data, status) = try await transport.send(request)
            return try AuthAPI.decodeRefresh(status: status, data: data).session(issuedAt: clock())
        }
        refreshing = task
        do {
            let fresh = try await task.value
            // signed out or signed in again meanwhile: that session wins
            guard refreshing == task, session?.refreshToken == start.refreshToken else { return session }
            refreshing = nil
            session = fresh
            storage.save(fresh)
            notify()
            return fresh
        } catch AuthError.signedOut {
            if refreshing == task { refreshing = nil }
            if session?.refreshToken == start.refreshToken { clear() }
            throw AuthError.signedOut
        } catch {
            if refreshing == task { refreshing = nil }
            throw error
        }
    }

    private func join(_ running: Task<AuthSession, Error>) async throws -> AuthSession? {
        let fresh = try await running.value
        // waiters may resume before the starter has stored it: the new pair is the answer unless
        // a sign-in or sign-out replaced the refresh meanwhile
        if refreshing == running || session?.refreshToken == fresh.refreshToken { return fresh }
        return session
    }

    /// Sends a request built for the current credentials. A 401 with a session refreshes once
    /// (single-flight) and sends again with the new token; any other answer comes back as is.
    public func perform(
        legacy: LegacyCredentials?,
        _ build: @Sendable (AuthCredentials) throws -> URLRequest
    ) async throws -> (Data, Int) {
        let credentials = AuthCredentials.choose(session: await validSession(), legacy: legacy)
        let first = try await transport.send(try build(credentials))
        guard first.1 == 401, let token = credentials.accessToken else { return first }
        let fresh: AuthSession?
        do {
            fresh = try await refresh(after: token)
        } catch {
            // refused (signed out now) or the network: the caller sees the 401
            return first
        }
        guard let fresh, fresh.accessToken != token else { return first }
        return try await transport.send(try build(AuthCredentials.choose(session: fresh, legacy: nil)))
    }

    private func notify() {
        changeCount += 1
        onChange?(session, changeCount)
    }
}

// MARK: - Session changes on the phone

/// How the phone's session moved from one value to the next (COCH-41). The app wipes what
/// belongs to the account (dashboard cache, web storage, HTTP cache, running sync ledger) when
/// an account ends, whether the user signed out or a refused refresh cleared it; a seed athlete
/// signing in is the same person moving to an account and keeps everything.
public enum AuthSessionTransition: Equatable, Sendable {
    case unchanged
    /// No session before (a new user, or a seed athlete binding Apple): nothing to wipe.
    case signedIn
    /// Same account, new tokens.
    case refreshed
    /// Signed out, deleted, or a refresh the server refused.
    case signedOut
    /// One account replaced by another without a sign-out in between.
    case switchedAccount

    public static func between(_ old: AuthSession?, _ new: AuthSession?) -> AuthSessionTransition {
        switch (old, new) {
        case (nil, nil): .unchanged
        case (nil, .some): .signedIn
        case (.some, nil): .signedOut
        case let (.some(old), .some(new)):
            if old.accountID != new.accountID { .switchedAccount }
            else if old == new { .unchanged }
            else { .refreshed }
        }
    }

    /// Whether what the phone kept for the previous account has to go.
    public var endsAccount: Bool { self == .signedOut || self == .switchedAccount }
}

/// When the app refreshes the access token on its own, so the embedded page never holds a dead
/// one (COCH-41).
public enum SessionFreshness {
    /// After a refresh that did not move the expiry (offline), the next try waits this long.
    public static let retryDelay: TimeInterval = 30

    /// Seconds to wait before the next refresh: none when the token is already inside the
    /// refresh leeway (cold start or a wake after a long sleep), `retryDelay` when the last
    /// refresh, made for `attemptedFor`, left the expiry where it was.
    public static func delay(
        expiresAt: Date, now: Date, attemptedFor: Date? = nil, leeway: TimeInterval = AuthSession.refreshLeeway
    ) -> TimeInterval {
        if let attemptedFor, expiresAt <= attemptedFor { return retryDelay }
        return max(0, expiresAt.timeIntervalSince(now) - leeway)
    }
}
