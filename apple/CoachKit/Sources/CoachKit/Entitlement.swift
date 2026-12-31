import Foundation

// Pro membership on the phone (COCH-46), against the server contract of P2.3a:
//
// - `GET /v1/me/entitlement` (Bearer, or the invite code + athlete id headers) → `Entitlement`.
//   A server that does not have it yet answers 404: the app then behaves exactly as before
//   (everyone free, the server's daily minutes still apply) and never shows an error.
// - `POST /v1/me/subscription/apple` (Bearer) `{ "signed_transaction": "<StoreKit 2 JWS>" }`
//   → the same `Entitlement`, after the server has verified the transaction with Apple.
//
// Running data, routes, the yearly heatmap and posters are free for everyone, always; Pro only
// adds longer live voice coaching each day. Nothing here logs a token or a transaction.

/// What the account may use today, as the server reports it.
public struct Entitlement: Codable, Equatable, Sendable {
    /// `free` or `pro`.
    public var plan: String
    public var isPro: Bool
    /// Live voice minutes the plan allows per day.
    public var dailyVoiceMinutes: Int
    public var usedVoiceMinutes: Double
    public var remainingVoiceMinutes: Double
    /// The App Store product the plan comes from, when it is a subscription.
    public var productID: String?
    /// ISO 8601; nil for a plan that does not expire.
    public var expiresAt: String?

    public init(
        plan: String, isPro: Bool, dailyVoiceMinutes: Int, usedVoiceMinutes: Double,
        remainingVoiceMinutes: Double, productID: String? = nil, expiresAt: String? = nil
    ) {
        self.plan = plan
        self.isPro = isPro
        self.dailyVoiceMinutes = dailyVoiceMinutes
        self.usedVoiceMinutes = usedVoiceMinutes
        self.remainingVoiceMinutes = remainingVoiceMinutes
        self.productID = productID
        self.expiresAt = expiresAt
    }

    enum CodingKeys: String, CodingKey {
        case plan
        case isPro = "is_pro"
        case dailyVoiceMinutes = "daily_voice_minutes"
        case usedVoiceMinutes = "used_voice_minutes"
        case remainingVoiceMinutes = "remaining_voice_minutes"
        case productID = "product_id"
        case expiresAt = "expires_at"
    }

    /// Lenient: a field the server leaves out (or an older server) reads as free / zero, so one
    /// missing number never hides the whole membership card.
    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        let plan = (try? c.decodeIfPresent(String.self, forKey: .plan)) ?? nil
        let isPro = (try? c.decodeIfPresent(Bool.self, forKey: .isPro)) ?? nil
        self.isPro = isPro ?? (plan == "pro")
        self.plan = plan ?? (self.isPro ? "pro" : "free")
        dailyVoiceMinutes = (try? c.decodeIfPresent(Int.self, forKey: .dailyVoiceMinutes))
            .flatMap { $0 }
            ?? ((try? c.decodeIfPresent(Double.self, forKey: .dailyVoiceMinutes)).flatMap { $0 }.map { Int($0) } ?? 0)
        usedVoiceMinutes = max(0, (try? c.decodeIfPresent(Double.self, forKey: .usedVoiceMinutes)).flatMap { $0 } ?? 0)
        remainingVoiceMinutes = max(0, (try? c.decodeIfPresent(Double.self, forKey: .remainingVoiceMinutes)).flatMap { $0 } ?? 0)
        productID = (try? c.decodeIfPresent(String.self, forKey: .productID)).flatMap { $0 }
        expiresAt = (try? c.decodeIfPresent(String.self, forKey: .expiresAt)).flatMap { $0 }
    }

    /// When the plan ends, if the server said and it parses.
    public var expiresDate: Date? {
        guard let expiresAt, !expiresAt.isEmpty else { return nil }
        let withFraction = ISO8601DateFormatter()
        withFraction.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let date = withFraction.date(from: expiresAt) { return date }
        return ISO8601DateFormatter().date(from: expiresAt)
    }

    /// How much of today's voice time is used, 0...1; 0 when the plan has no daily number.
    public var usedFraction: Double {
        let total = usedVoiceMinutes + remainingVoiceMinutes
        guard total > 0 else { return 0 }
        return min(1, max(0, usedVoiceMinutes / total))
    }

    /// Whole minutes left today, rounded down so the app never promises a minute it lacks.
    public var remainingWholeMinutes: Int { Int(remainingVoiceMinutes.rounded(.down)) }
}

/// What `GET /v1/me/entitlement` came back with.
public enum EntitlementLookup: Equatable, Sendable {
    case known(Entitlement)
    /// The server does not offer memberships yet (404 / 405 / 501): behave as before, quietly.
    case unavailable
    /// Nobody signed in, or the credentials were refused.
    case signedOut
    /// Anything else (5xx, unreadable body): keep what was shown before and try again later.
    case failed(status: Int)

    public static func interpret(status: Int, data: Data) -> EntitlementLookup {
        switch status {
        case 200..<300:
            guard let entitlement = try? JSONDecoder().decode(Entitlement.self, from: data) else {
                return .failed(status: status)
            }
            return .known(entitlement)
        case 404, 405, 501: return .unavailable
        case 401, 403: return .signedOut
        default: return .failed(status: status)
        }
    }
}

/// What `POST /v1/me/subscription/apple` came back with, and what to do with the transaction.
public enum SubscriptionSyncOutcome: Equatable, Sendable {
    /// The server granted it: show the new entitlement and finish the transaction.
    case synced(Entitlement)
    /// The server does not take subscriptions yet: finish the transaction and unlock Pro from
    /// the App Store's own record, so a paying runner never waits on the server.
    case serverNotReady
    /// Not signed in with Apple (subscriptions belong to an account).
    case needsSignIn
    /// Offline, 5xx, a refusal: keep the transaction unfinished; StoreKit hands it back through
    /// `Transaction.updates` and the next launch tries again.
    case retryLater(status: Int)

    public static func interpret(status: Int, data: Data) -> SubscriptionSyncOutcome {
        switch status {
        case 200..<300:
            guard let entitlement = try? JSONDecoder().decode(Entitlement.self, from: data) else {
                return .retryLater(status: status)
            }
            return .synced(entitlement)
        case 404, 405, 501: return .serverNotReady
        case 401, 403: return .needsSignIn
        default: return .retryLater(status: status)
        }
    }

    /// Whether the transaction may be finished now. Unfinished ones come back, which is the retry.
    public var finishesTransaction: Bool {
        switch self {
        case .synced, .serverNotReady: true
        case .needsSignIn, .retryLater: false
        }
    }
}

/// The two requests, built here so tests can check them without a network.
public enum EntitlementAPI {
    public static let entitlementPath = "v1/me/entitlement"
    public static let appleSubscriptionPath = "v1/me/subscription/apple"

    public static func entitlementRequest(base: URL, credentials: AuthCredentials) -> URLRequest {
        var request = URLRequest(url: CoachSite.root(base).appending(path: entitlementPath), timeoutInterval: 10)
        request.httpMethod = "GET"
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        credentials.apply(to: &request)
        return request
    }

    public static func appleSubscriptionRequest(
        base: URL, credentials: AuthCredentials, signedTransaction: String
    ) throws -> URLRequest {
        var request = URLRequest(url: CoachSite.root(base).appending(path: appleSubscriptionPath), timeoutInterval: 20)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        credentials.apply(to: &request)
        request.httpBody = try JSONEncoder().encode(["signed_transaction": signedTransaction])
        return request
    }
}

/// The client the app talks to; the iOS side implements it over the signed-in session, tests
/// over a fake.
public protocol EntitlementService: Sendable {
    func fetchEntitlement() async -> EntitlementLookup
    func syncAppleTransaction(signedTransaction: String) async -> SubscriptionSyncOutcome
}

/// The App Store products (also in `apple/CoachW.storekit`).
public enum ProPlan: String, CaseIterable, Sendable, Identifiable {
    case monthly = "com.earayu.coachw.pro.monthly"
    case yearly = "com.earayu.coachw.pro.yearly"

    public var id: String { rawValue }
    public var productID: String { rawValue }

    public static var productIDs: [String] { allCases.map(\.rawValue) }

    public var title: String {
        switch self {
        case .monthly: "Pro 月度会员"
        case .yearly: "Pro 年度会员"
        }
    }

    /// For the auto-renewal line under the price.
    public var periodText: String {
        switch self {
        case .monthly: "每月"
        case .yearly: "每年"
        }
    }

    /// Offered first and preselected.
    public static let preferred: ProPlan = .yearly
}

/// Whether to treat the runner as Pro: the server's word when it has one, otherwise an active
/// App Store subscription this device can see (a server without memberships yet, or offline).
public enum ProStatus {
    public static func isPro(server: Entitlement?, activeProductIDs: Set<String>) -> Bool {
        if server?.isPro == true { return true }
        return !activeProductIDs.isDisjoint(with: ProPlan.productIDs)
    }
}

/// Links every paywall, the welcome screen and Settings show (App Store Guideline 3.1.2, 5.1.1).
public enum LegalLinks {
    /// The bilingual policy page the site serves (COCH-42); always the official site, also in
    /// developer builds pointed at another server, because that is what App Review reads.
    public static let privacyPolicy = URL(string: "https://coach.apemind.ai/privacy")!
    /// Apple's standard licensed application end user license agreement.
    public static let termsOfUse = URL(string: "https://www.apple.com/legal/internet-services/itunes/dev/stdeula/")!
}
