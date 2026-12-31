import Foundation

/// The athlete's own profile from `GET / PATCH /v1/me/profile` (server/src/coachw/api/profiles.py,
/// docs/spec.md 11.2). The public page lives at `/u/{handle}` once `isPublic` is on.
public struct AthleteProfile: Codable, Equatable, Sendable {
    public var handle: String?
    public var displayName: String
    public var isPublic: Bool
    public var privacyTrimM: Int

    /// What the server answers for an athlete it has not stored anything for yet.
    public static let new = AthleteProfile(handle: nil, displayName: "", isPublic: false, privacyTrimM: 200)

    public init(handle: String?, displayName: String, isPublic: Bool, privacyTrimM: Int) {
        self.handle = handle
        self.displayName = displayName
        self.isPublic = isPublic
        self.privacyTrimM = privacyTrimM
    }

    enum CodingKeys: String, CodingKey {
        case handle
        case displayName = "display_name"
        case isPublic = "is_public"
        case privacyTrimM = "privacy_trim_m"
    }
}

/// A `PATCH /v1/me/profile` body: only the fields set here are sent, so the server leaves the
/// others alone. `handle: .clear` sends an explicit `null`, which removes the handle.
public struct ProfileChanges: Encodable, Equatable, Sendable {
    public enum Handle: Equatable, Sendable {
        case set(String)
        case clear
    }

    public var handle: Handle?
    public var displayName: String?
    public var isPublic: Bool?
    public var privacyTrimM: Int?

    public init(handle: Handle? = nil, displayName: String? = nil, isPublic: Bool? = nil, privacyTrimM: Int? = nil) {
        self.handle = handle
        self.displayName = displayName
        self.isPublic = isPublic
        self.privacyTrimM = privacyTrimM
    }

    /// The changes that turn `old` into `new`, as the form edited it. Handles are sent trimmed and
    /// lowercased like the server stores them; an emptied handle field clears the handle.
    public init(from old: AthleteProfile, to new: AthleteProfile) {
        let newHandle = new.handle.map(ProfileHandle.normalize).flatMap { $0.isEmpty ? nil : $0 }
        if newHandle != old.handle { handle = newHandle.map(Handle.set) ?? .clear }
        let name = new.displayName.trimmingCharacters(in: .whitespacesAndNewlines)
        if name != old.displayName { displayName = name }
        if new.isPublic != old.isPublic { isPublic = new.isPublic }
        if new.privacyTrimM != old.privacyTrimM { privacyTrimM = new.privacyTrimM }
    }

    public var isEmpty: Bool { handle == nil && displayName == nil && isPublic == nil && privacyTrimM == nil }

    public func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: AthleteProfile.CodingKeys.self)
        switch handle {
        case .set(let value): try container.encode(value, forKey: .handle)
        case .clear: try container.encodeNil(forKey: .handle)
        case nil: break
        }
        try container.encodeIfPresent(displayName, forKey: .displayName)
        try container.encodeIfPresent(isPublic, forKey: .isPublic)
        try container.encodeIfPresent(privacyTrimM, forKey: .privacyTrimM)
    }
}

/// The handle rules of `server/src/coachw/workouts/store.py` (`HANDLE_RE`, `RESERVED_HANDLES`),
/// checked while typing so most mistakes never reach the server.
public enum ProfileHandle {
    public static let maxLength = 30

    public enum Problem: Equatable, Sendable {
        case tooShort
        case tooLong
        case badCharacters
        case badFirstCharacter
        case reserved

        /// Plain words for the form.
        public var message: String {
            switch self {
            case .tooShort: "至少 2 个字符"
            case .tooLong: "最多 30 个字符"
            case .badCharacters: "只能用小写字母、数字、下划线和短横线"
            case .badFirstCharacter: "请以字母或数字开头"
            case .reserved: "这个短名被系统保留了，换一个吧"
            }
        }
    }

    static let reserved: Set<String> = [
        "about", "admin", "api", "app", "assets", "help", "login", "me", "settings", "static", "u",
        "support", "www", "v1", "coach", "coach-w", "coachw", "running", "null", "undefined",
    ]

    public static func normalize(_ raw: String) -> String {
        raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
    }

    /// Why `handle` (already normalized) cannot be used, or nil when it can.
    public static func problem(_ handle: String) -> Problem? {
        let scalars = Array(handle.unicodeScalars)
        let isAlnum: (Unicode.Scalar) -> Bool = { ("a"..."z").contains($0) || ("0"..."9").contains($0) }
        if scalars.contains(where: { !isAlnum($0) && $0 != "_" && $0 != "-" }) { return .badCharacters }
        if let first = scalars.first, !isAlnum(first) { return .badFirstCharacter }
        if scalars.count < 2 { return .tooShort }
        if scalars.count > maxLength { return .tooLong }
        if reserved.contains(handle) { return .reserved }
        return nil
    }
}

/// Addresses on the coach-w site, which serves the web dashboard next to the API (COCH-27).
public enum CoachSite {
    public static let defaultBase = URL(string: "https://coach.apemind.ai")!

    /// The athlete's own dashboard, embedded in the app's 「数据」 tab.
    public static func dashboard(base: URL) -> URL { root(base).appending(path: "app/dashboard") }

    /// The public page for `handle`, e.g. `https://coach.apemind.ai/u/runner`.
    public static func publicPage(base: URL, handle: String) -> URL? {
        let normalized = ProfileHandle.normalize(handle)
        guard ProfileHandle.problem(normalized) == nil else { return nil }
        return root(base).appending(path: "u").appending(path: normalized)
    }

    /// Scheme, host and port only: a base typed with a path or query never leaks into links.
    public static func root(_ base: URL) -> URL {
        var parts = URLComponents()
        parts.scheme = base.scheme?.lowercased()
        parts.host = base.host
        parts.port = base.port
        return parts.url ?? base
    }
}

public enum ProfileError: Error, Equatable, Sendable {
    case invalidBaseURL
    /// 401: the invite code is wrong.
    case unknownInvite
    /// 403: this athlete id belongs to another invite.
    case otherInvite
    /// 409: someone already has the handle.
    case handleTaken
    /// 422: the server did not accept a field; the detail is for diagnostics, not the UI.
    case rejected(String)
    /// 404: the server has no profile service (no database).
    case unavailable
    case server(Int)
    case badResponse

    /// Plain words for the profile sheet.
    public var message: String {
        switch self {
        case .invalidBaseURL: "服务地址不对，请在设置里检查"
        case .unknownInvite: "登录已过期，请到设置里重新登录"
        case .otherInvite: "这台手机的跑步记录属于另一个账号"
        case .handleTaken: "这个短名已经被别人用了，换一个吧"
        case .rejected: "填写的内容有误，请检查后再保存"
        case .unavailable: "主页服务暂时不可用，请稍后再试"
        case .server: "服务暂时不可用，请稍后再试"
        case .badResponse: "服务返回的数据看不懂，请稍后再试"
        }
    }
}

/// Builds the requests and reads the answers of the profile API; the app only runs them.
public enum ProfileAPI {
    public static let inviteHeader = "X-Invite-Code"
    public static let athleteHeader = "X-Athlete-Id"

    public static func getRequest(base: String, inviteCode: String, athleteID: String) throws -> URLRequest {
        try getRequest(base: base, credentials: legacy(inviteCode, athleteID))
    }

    public static func getRequest(base: String, credentials: AuthCredentials) throws -> URLRequest {
        try request(method: "GET", base: base, credentials: credentials)
    }

    public static func patchRequest(
        _ changes: ProfileChanges, base: String, inviteCode: String, athleteID: String
    ) throws -> URLRequest {
        try patchRequest(changes, base: base, credentials: legacy(inviteCode, athleteID))
    }

    public static func patchRequest(
        _ changes: ProfileChanges, base: String, credentials: AuthCredentials
    ) throws -> URLRequest {
        var request = try request(method: "PATCH", base: base, credentials: credentials)
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONEncoder().encode(changes)
        return request
    }

    /// The profile in a 200 answer, or the error the status stands for.
    public static func decode(status: Int, data: Data) throws -> AthleteProfile {
        switch status {
        case 200:
            guard let profile = try? JSONDecoder().decode(AthleteProfile.self, from: data) else {
                throw ProfileError.badResponse
            }
            return profile
        case 401: throw ProfileError.unknownInvite
        case 403: throw ProfileError.otherInvite
        case 404: throw ProfileError.unavailable
        case 409: throw ProfileError.handleTaken
        case 422: throw ProfileError.rejected(String(decoding: data.prefix(500), as: UTF8.self))
        default: throw ProfileError.server(status)
        }
    }

    /// Credentials travel in headers, never in the URL (they would end up in server logs).
    static func legacy(_ inviteCode: String, _ athleteID: String) -> AuthCredentials {
        .legacy(LegacyCredentials(inviteCode: inviteCode, athleteID: athleteID))
    }

    /// Bearer when signed in, the invite headers otherwise (COCH-41).
    static func request(method: String, base: String, credentials: AuthCredentials) throws -> URLRequest {
        guard let url = ServerAddress.parse(base) else { throw ProfileError.invalidBaseURL }
        var request = URLRequest(url: url.appending(path: "v1/me/profile"), timeoutInterval: 15)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        credentials.apply(to: &request)
        return request
    }
}
