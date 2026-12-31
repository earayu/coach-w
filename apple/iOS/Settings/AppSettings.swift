import CoachKit
import Foundation
import Observation
import Security

/// Small Keychain wrapper for the few secrets the app keeps (spec 3.1).
enum Keychain {
    private static let service = "com.earayu.coachw"

    static func get(_ account: String) -> String? {
        data(account).flatMap { String(data: $0, encoding: .utf8) }
    }

    static func set(_ account: String, _ value: String?) {
        // Readable while locked after first unlock: voice sessions run with the screen off.
        setData(account, value.flatMap { $0.isEmpty ? nil : Data($0.utf8) }, accessible: kSecAttrAccessibleAfterFirstUnlock)
    }

    static func data(_ account: String) -> Data? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
        ]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess else { return nil }
        return item as? Data
    }

    static func setData(_ account: String, _ value: Data?, accessible: CFString) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(query as CFDictionary)
        guard let value, !value.isEmpty else { return }
        var attributes = query
        attributes[kSecValueData as String] = value
        attributes[kSecAttrAccessible as String] = accessible
        SecItemAdd(attributes as CFDictionary, nil)
    }
}

/// The Sign in with Apple session in the Keychain (COCH-41), never in UserDefaults: access and
/// refresh tokens, expiry, user and athlete id, as one JSON item. This device only (no backup,
/// no iCloud Keychain), readable after the first unlock so a run in a locked pocket can still
/// reach the coach and upload.
struct KeychainAuthSessionStore: AuthSessionStorage {
    static let account = "auth_session"

    func load() -> AuthSession? {
        guard let data = Keychain.data(Self.account) else { return nil }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .secondsSince1970
        return try? decoder.decode(AuthSession.self, from: data)
    }

    func save(_ session: AuthSession) {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .secondsSince1970
        guard let data = try? encoder.encode(session) else { return }
        Keychain.setData(Self.account, data, accessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly)
    }

    func clear() {
        Keychain.setData(Self.account, nil, accessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly)
    }
}

/// Who this athlete is and how to reach the server.
@MainActor
@Observable
final class AppSettings {
    static let shared = AppSettings()

    /// Generated once per install, kept in the Keychain: the identity of an athlete who has not
    /// signed in yet, and the one a seed athlete's runs are claimed with.
    let installAthleteID: String

    /// The athlete every request speaks for: the signed-in account's, or this install's.
    var athleteID: String { session?.athleteID ?? installAthleteID }

    /// The Sign in with Apple session (COCH-41), mirrored from `auth` for the screens.
    private(set) var session: AuthSession?
    /// Holds the session in the Keychain and keeps its token fresh (single-flight refresh).
    let auth: AuthSessionManager
    @ObservationIgnored private var sessionChangeCount = 0

    var isSignedIn: Bool { session != nil }

    /// An athlete from the invite-code days who has not signed in with Apple yet: everything
    /// keeps working, and the app offers to bind an Apple account.
    var isLegacyOnly: Bool { session == nil && !trimmedInviteCode.isEmpty }

    /// The invite code and this install's athlete id, when there is an invite code.
    var legacyCredentials: LegacyCredentials? {
        let legacy = LegacyCredentials(inviteCode: trimmedInviteCode, athleteID: installAthleteID)
        return legacy.isUsable ? legacy : nil
    }

    /// What requests carry right now (no refresh: go through `auth.perform` for that).
    var credentials: AuthCredentials { .choose(session: session, legacy: legacyCredentials) }

    /// Identifies the account on this site, not its token: changes on sign-in, sign-out and
    /// another invite code, never on a token refresh.
    var accountKey: String {
        let who = session.map { "account:\($0.accountID)" } ?? "invite:\(trimmedInviteCode)"
        return "\(siteURL.absoluteString)|\(who)"
    }

    /// The dashboard cache's owner for the current account; nil when there is none.
    var cacheOwner: DashboardCacheOwner? {
        guard isConfigured else { return nil }
        if let session { return .signedIn(site: siteURL, session: session) }
        return DashboardCacheOwner(site: siteURL, athleteID: installAthleteID, inviteCode: trimmedInviteCode)
    }

    /// Sends a request built for the current credentials; a 401 with a session refreshes once
    /// and retries. Returns the body and status.
    func perform(_ build: @escaping @Sendable (AuthCredentials) throws -> URLRequest) async throws -> (Data, Int) {
        try await auth.perform(legacy: legacyCredentials, build)
    }

    /// The session `auth` holds, mirrored on the main actor; an older notice that arrives late
    /// (`count` not newer than the last one) is dropped. When an account ends here, whether by
    /// sign-out, deletion or a refresh the server refused, the phone forgets what it kept for it;
    /// the returned task finishes once it has. A seed athlete signing in keeps everything.
    @discardableResult
    func applySession(_ new: AuthSession?, _ count: Int) -> Task<Void, Never>? {
        guard count > sessionChangeCount else { return nil }
        sessionChangeCount = count
        let transition = AuthSessionTransition.between(session, new)
        session = new
        keepSessionFresh()
        guard transition.endsAccount else { return nil }
        diag("account", "account ended on the phone (\(transition)), clearing local data")
        let previous = accountWipe
        accountWipe = Task {
            await previous?.value
            await AccountService.wipeLocalData(settings: self)
        }
        return accountWipe
    }

    /// The latest wipe `applySession` started.
    @ObservationIgnored private(set) var accountWipe: Task<Void, Never>?

    @ObservationIgnored private var freshness: Task<Void, Never>?

    /// While signed in, refreshes the access token shortly before it expires, so the embedded
    /// page (which sends the token itself) never holds a dead one. Refreshes are single-flight
    /// in `auth`, so this never races a request's own refresh.
    func keepSessionFresh() {
        freshness?.cancel()
        guard let expiresAt = session?.expiresAt else {
            freshness = nil
            return
        }
        let auth = auth
        freshness = Task {
            var due = expiresAt
            var attemptedFor: Date?
            while !Task.isCancelled {
                // already due (cold start, a long sleep): now; offline, a refresh that did not
                // move the expiry tries again in half a minute, not in a tight loop
                let wait = SessionFreshness.delay(expiresAt: due, now: .now, attemptedFor: attemptedFor)
                if wait > 0 { try? await Task.sleep(for: .seconds(wait)) }
                guard !Task.isCancelled, let fresh = await auth.validSession() else { return }
                attemptedFor = due
                due = fresh.expiresAt
            }
        }
    }

    /// As typed. Stored, compared and sent trimmed: pasted codes often carry a trailing newline.
    var inviteCode: String {
        didSet { Keychain.set("invite_code", inviteCode.trimmedForSettings) }
    }

    /// Server base URL: `https://coach.apemind.ai` unless a developer build points it elsewhere,
    /// e.g. `http://192.168.1.10:8000`. Nobody using the app has to know it exists.
    var apiBaseURL: String {
        didSet {
            UserDefaults.standard.set(apiBaseURL.trimmedForSettings, forKey: "api_base_url")
            let base = apiBaseURL
            Task { [auth] in await auth.setBase(base) }
        }
    }

    /// Voice provider chosen by the athlete (`""` = server default `COACHW_PROVIDER`).
    var voiceProvider: String {
        didSet { UserDefaults.standard.set(voiceProvider, forKey: "voice_provider") }
    }

    /// Developer setting (testing phase, spec 4.2.1): the text model that writes the coach's
    /// cues before the realtime model speaks them; "" lets the realtime model speak alone.
    var cueWriter: String {
        didSet { UserDefaults.standard.set(cueWriter, forKey: "cue_writer") }
    }

    /// The coach connects by itself when a workout starts (spec 7.6). Off: the watch records and
    /// buzzes only, and the coach comes when called.
    var coachJoinsWorkouts: Bool {
        didSet { UserDefaults.standard.set(coachJoinsWorkouts, forKey: "coach_joins_workouts") }
    }

    /// Whether starting a workout should bring the coach along right now.
    var wantsCoachForWorkout: Bool { coachJoinsWorkouts && isConfigured }

    #if DEBUG
    /// Developer builds only: what the server offers (`server/src/coachw/session.py`
    /// DEFAULT_WRITER_MODELS). Release builds keep the default and never show model names.
    static let cueWriters: [(id: String, title: String, detail: String)] = [
        ("", "实时模型直接说", "最快，但不太会结合常识看数据"),
        ("qwen3.8-flash", "Qwen3.8 Flash 先写稿", "约慢 1 秒，懂常识"),
        ("qwen3.8-max", "Qwen3.8 Max 先写稿", "约慢 1.5 秒，最懂常识"),
        ("deepseek-v4.1-flash", "DeepSeek V4.1 Flash 先写稿", "约慢 0.6 秒"),
    ]
    static let defaultCueWriter = "qwen3.8-flash"
    #else
    /// Release builds send none and leave it to the server: no model name ships in the app.
    static let defaultCueWriter = ""
    #endif

    var trimmedInviteCode: String { inviteCode.trimmedForSettings }

    /// The site that serves the dashboard and public pages, next to the API.
    var siteURL: URL { serverURL ?? CoachSite.defaultBase }

    /// Only `http` / `https` with a host counts as configured.
    var serverURL: URL? { ServerAddress.parse(apiBaseURL) }

    /// Signed in, or still on an invite code: the app has someone to speak for.
    var isConfigured: Bool { serverURL != nil && (session != nil || !trimmedInviteCode.isEmpty) }

    /// Drops surrounding whitespace from the in-memory values too, e.g. when the settings close.
    func normalize() {
        if inviteCode != trimmedInviteCode { inviteCode = trimmedInviteCode }
        let url = apiBaseURL.trimmedForSettings
        if apiBaseURL != url { apiBaseURL = url }
    }

    private init() {
        if let existing = Keychain.get("athlete_id") {
            installAthleteID = existing
        } else {
            installAthleteID = UUID().uuidString.lowercased()
            Keychain.set("athlete_id", installAthleteID)
        }
        inviteCode = (Keychain.get("invite_code") ?? "").trimmedForSettings
        #if DEBUG
        let savedURL = (UserDefaults.standard.string(forKey: "api_base_url") ?? "").trimmedForSettings
        apiBaseURL = savedURL.isEmpty ? CoachSite.defaultBase.absoluteString : savedURL
        #else
        // release builds have no server field: always the official server, so a development
        // address saved by an earlier build (e.g. a LAN `http://192.168.x.x`) cannot strand anyone
        apiBaseURL = CoachSite.defaultBase.absoluteString
        #endif
        voiceProvider = UserDefaults.standard.string(forKey: "voice_provider") ?? ""
        cueWriter = UserDefaults.standard.string(forKey: "cue_writer") ?? Self.defaultCueWriter
        coachJoinsWorkouts = UserDefaults.standard.object(forKey: "coach_joins_workouts") as? Bool ?? true
        #if !DEBUG
        // a model name saved by an older build is not sent any more
        cueWriter = Self.defaultCueWriter
        #endif
        #if DEBUG
        // Development builds can be configured at launch, e.g.
        // `xcrun devicectl device process launch --environment-variables '{"COACHW_API_BASE_URL": "..."}'`
        let env = ProcessInfo.processInfo.environment
        if let url = env["COACHW_API_BASE_URL"]?.trimmedForSettings {
            apiBaseURL = url
            UserDefaults.standard.set(url, forKey: "api_base_url")
        }
        if let code = env["COACHW_INVITE_CODE"]?.trimmedForSettings {
            inviteCode = code
            Keychain.set("invite_code", code)
        }
        if let provider = env["COACHW_VOICE_PROVIDER"]?.trimmedForSettings {
            voiceProvider = provider
            UserDefaults.standard.set(provider, forKey: "voice_provider")
        }
        #endif
        let storage = KeychainAuthSessionStore()
        session = storage.load()
        auth = AuthSessionManager(storage: storage, base: _apiBaseURL, onChange: { new, count in
            Task { @MainActor in AppSettings.shared.applySession(new, count) }
        })
        keepSessionFresh()
    }

    #if DEBUG
    /// Development builds connect to the coach right after launch when this is set.
    var autoConnect: Bool { ProcessInfo.processInfo.environment["COACHW_AUTOCONNECT"] == "1" }
    #else
    var autoConnect: Bool { false }
    #endif
}
