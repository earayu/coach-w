import CryptoKit
import Foundation

/// Who a cached dashboard belongs to: the server it came from, the install's athlete id and the
/// invite code it was read with. Another server or invite code is another account, so its cache
/// never shows up for this one. Only a hash of the invite code is kept on disk.
public struct DashboardCacheOwner: Equatable, Sendable {
    /// Scheme, host and port of the site, e.g. `https://coach.apemind.ai`.
    public let origin: URL
    public let athleteID: String
    public let inviteFingerprint: String

    public init(site: URL, athleteID: String, inviteCode: String) {
        origin = CoachSite.root(site)
        self.athleteID = athleteID
        let digest = SHA256.hash(data: Data(inviteCode.trimmedForSettings.utf8))
        inviteFingerprint = digest.map { String(format: "%02x", $0) }.joined()
    }

    /// A signed-in account (COCH-41): keyed by the account, not the access token, so a token
    /// refresh keeps the cache and another account never sees it.
    public static func signedIn(site: URL, session: AuthSession) -> DashboardCacheOwner {
        DashboardCacheOwner(site: site, athleteID: session.athleteID, inviteCode: "account:\(session.accountID)")
    }

    /// No account to cache for: nothing is read or written.
    public var isEmpty: Bool {
        athleteID.isEmpty || inviteFingerprint == Self.emptyInvite || origin.host == nil
    }

    private static let emptyInvite = SHA256.hash(data: Data()).map { String(format: "%02x", $0) }.joined()
}

/// The last `GET /v1/me/dashboard?year=all` answer, kept on disk so the 「数据」 tab renders at
/// once and refreshes behind it (COCH-35, stale-while-revalidate).
///
/// One file, `dashboard_cache.json`, holding one owner's dashboard: reading it for anyone else
/// returns nothing, and writing for a new owner replaces it. The dashboard is stored as the
/// server's JSON object, untouched apart from being validated.
public struct DashboardCache: Sendable {
    public static let fileName = "dashboard_cache.json"
    /// A whole-history dashboard is a few hundred KB; anything far bigger is not one.
    public static let maxBytes = 8 * 1024 * 1024
    static let version = 2

    public let fileURL: URL

    public init(directory: URL) {
        fileURL = directory.appending(path: Self.fileName)
    }

    /// The cached dashboard JSON for `owner`, or nil when there is none, it is someone else's,
    /// or the file is damaged (a damaged file is removed).
    public func read(for owner: DashboardCacheOwner) -> Entry? {
        guard !owner.isEmpty, let data = try? Data(contentsOf: fileURL) else { return nil }
        guard data.count <= Self.maxBytes + 4096,
              let file = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              file["version"] as? Int == Self.version,
              let dashboard = file["dashboard"] as? [String: Any],
              let savedAt = file["savedAt"] as? Double,
              let json = try? JSONSerialization.data(withJSONObject: dashboard)
        else {
            clear()
            return nil
        }
        guard file["origin"] as? String == owner.origin.absoluteString,
              file["athleteId"] as? String == owner.athleteID,
              file["invite"] as? String == owner.inviteFingerprint
        else { return nil }
        return Entry(json: json, savedAt: Date(timeIntervalSince1970: savedAt))
    }

    /// Saves `json` (a dashboard object) for `owner`, replacing whatever was there. Written
    /// atomically and excluded from backups: the server has it all anyway.
    public func write(_ json: Data, for owner: DashboardCacheOwner, at date: Date = .now) throws {
        guard !owner.isEmpty else { throw Problem.noOwner }
        let dashboard = try DashboardAPI.validatedObject(json)
        let file: [String: Any] = [
            "version": Self.version,
            "origin": owner.origin.absoluteString,
            "athleteId": owner.athleteID,
            "invite": owner.inviteFingerprint,
            "savedAt": date.timeIntervalSince1970,
            "dashboard": dashboard,
        ]
        let data = try JSONSerialization.data(withJSONObject: file)
        let manager = FileManager.default
        try manager.createDirectory(at: fileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: fileURL, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        var url = fileURL
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? url.setResourceValues(values)
    }

    /// Drops the cache, e.g. when the invite code changes or is removed.
    public func clear() {
        try? FileManager.default.removeItem(at: fileURL)
    }

    public struct Entry: Equatable, Sendable {
        /// A JSON object, ready for `DashboardBridge.bootDataScript`.
        public let json: Data
        public let savedAt: Date

        /// The dashboard lists at least one run (its `runs` array, spec 11.2): a returning
        /// runner, whom the first-run guide leaves alone (COCH-50). An account that only ever
        /// fetched its empty dashboard does not count.
        public var hasRuns: Bool { Self.hasRuns(json) }

        public static func hasRuns(_ json: Data) -> Bool {
            guard let object = try? JSONSerialization.jsonObject(with: json) as? [String: Any],
                  let runs = object["runs"] as? [Any]
            else { return false }
            return !runs.isEmpty
        }
    }

    public enum Problem: Error, Equatable, Sendable {
        case noOwner
    }
}

/// Builds the dashboard request and checks its answer; the app only runs it (spec 11.2).
public enum DashboardAPI {
    public static func request(
        base: String, inviteCode: String, athleteID: String, year: String = "all"
    ) throws -> URLRequest {
        try request(
            base: base,
            credentials: .legacy(LegacyCredentials(inviteCode: inviteCode, athleteID: athleteID)),
            year: year
        )
    }

    /// Bearer when signed in, the invite headers otherwise (COCH-41).
    public static func request(base: String, credentials: AuthCredentials, year: String = "all") throws -> URLRequest {
        guard let url = ServerAddress.parse(base) else { throw ProfileError.invalidBaseURL }
        var components = URLComponents(url: url.appending(path: "v1/me/dashboard"), resolvingAgainstBaseURL: false)
        // the year is the only thing in the query; credentials go in headers
        components?.queryItems = [URLQueryItem(name: "year", value: year)]
        guard let full = components?.url else { throw ProfileError.invalidBaseURL }
        var request = URLRequest(url: full, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 20)
        request.httpMethod = "GET"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        credentials.apply(to: &request)
        return request
    }

    /// The dashboard JSON in a 200 answer, or the error the status stands for.
    public static func decode(status: Int, data: Data) throws -> Data {
        switch status {
        case 200:
            guard let object = try? validatedObject(data) else { throw ProfileError.badResponse }
            return try JSONSerialization.data(withJSONObject: object)
        case 401, 422: throw ProfileError.unknownInvite
        case 403: throw ProfileError.otherInvite
        case 404: throw ProfileError.unavailable
        default: throw ProfileError.server(status)
        }
    }

    /// The JSON object a dashboard is, refused when it is too big, not an object, or plainly not
    /// a dashboard (no `summary` / `runs`).
    static func validatedObject(_ data: Data) throws -> [String: Any] {
        guard data.count <= DashboardCache.maxBytes,
              let object = try JSONSerialization.jsonObject(with: data) as? [String: Any],
              object["summary"] is [String: Any] || object["runs"] is [Any]
        else { throw ProfileError.badResponse }
        return object
    }
}
