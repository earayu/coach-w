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

/// What `POST /v1/me/subscription/apple` came back with, and what to do with the transaction
/// (server contract: `server/src/coachw/api/entitlement.py`, COCH-45).
///
/// A transaction is finished only once the server has confirmed delivery (`synced` with Pro on).
/// Every other answer leaves it unfinished: StoreKit hands it back through `Transaction.updates`
/// / `Transaction.unfinished`, and the app tries again at the next launch or sign-in.
public enum SubscriptionSyncOutcome: Equatable, Sendable {
    /// 2xx: the server recorded it and answers with the account's entitlement.
    case synced(Entitlement)
    /// 404 / 405 / 501: the server does not take subscriptions yet.
    case serverNotReady
    /// 401: not signed in with Apple, or the session ended.
    case needsSignIn
    /// 403 (the purchase's `appAccountToken` is another account's) or 409 (this subscription
    /// already unlocks another account).
    case belongsToAnotherAccount
    /// 422: invalid, expired, revoked or not a Pro product. Also the server's answer after it
    /// recorded a refund or revocation.
    case rejected
    /// 5xx, 429, no answer, an unreadable body: try again later.
    case retryLater(status: Int)

    public static func interpret(status: Int, data: Data) -> SubscriptionSyncOutcome {
        switch status {
        case 200..<300:
            guard let entitlement = try? JSONDecoder().decode(Entitlement.self, from: data) else {
                return .retryLater(status: status)
            }
            return .synced(entitlement)
        case 401: return .needsSignIn
        case 403, 409: return .belongsToAnotherAccount
        case 422: return .rejected
        case 404, 405, 501: return .serverNotReady
        default: return .retryLater(status: status)
        }
    }

    /// Only a confirmed delivery finishes the transaction.
    public var finishesTransaction: Bool {
        if case .synced(let entitlement) = self { return entitlement.isPro }
        return false
    }

    /// How good a result is when restore syncs several transactions: the best one stands, so a
    /// later transaction's failure never hides an earlier confirmed Pro.
    var rank: Int {
        switch self {
        case .synced(let e): e.isPro ? 6 : 2
        case .serverNotReady: 5
        case .belongsToAnotherAccount: 4
        case .rejected: 3
        case .needsSignIn: 1
        case .retryLater: 0
        }
    }

    /// The better of two results (the earlier one on a tie).
    public static func preferred(_ current: SubscriptionSyncOutcome?, _ next: SubscriptionSyncOutcome) -> SubscriptionSyncOutcome {
        guard let current else { return next }
        return next.rank > current.rank ? next : current
    }
}

/// A refunded or revoked transaction (`revocationDate != nil`): the server is told first (it
/// records the revocation and answers 422), and the transaction is finished only once the
/// server's entitlement has been read back and Pro is off. Offline, 5xx, signed out, a server
/// without subscriptions: keep it for the next try.
public enum RevocationSync {
    public static func finishes(outcome: SubscriptionSyncOutcome, afterwards lookup: EntitlementLookup) -> Bool {
        guard outcome == .rejected, case .known(let entitlement) = lookup else { return false }
        return !entitlement.isPro
    }
}

/// `POST /v1/session` answers 429 for two reasons (`server/src/coachw/api/app.py`): the request
/// rate limit, or today's voice minutes are used up. Only the second one offers Pro.
public enum SessionTooManyRequests: Equatable, Sendable {
    case rateLimited
    case dailyMinutesUsedUp

    public static func classify(body: Data) -> SessionTooManyRequests {
        let detail = (try? JSONSerialization.jsonObject(with: body) as? [String: Any])?["detail"] as? String ?? ""
        return detail.localizedCaseInsensitiveContains("daily voice minutes") ? .dailyMinutesUsedUp : .rateLimited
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

/// Whether to treat the runner as Pro: only when the current account's server confirmed it.
/// The server grants the voice minutes, so a subscription this Apple ID holds never makes anyone
/// Pro on its own: not while the server has no memberships yet (404), not after a failed sync,
/// not for another account signed in on the same phone. Such a transaction stays unfinished and
/// is delivered once the server takes it.
public enum ProStatus {
    public static func isPro(server: Entitlement?) -> Bool {
        server?.isPro == true
    }

    /// This Apple ID holds an active Pro subscription the server has not confirmed: the paywall
    /// may say it is waiting to sync, never that Pro is on.
    public static func hasUnconfirmedLocalSubscription(server: Entitlement?, activeProductIDs: Set<String>) -> Bool {
        !isPro(server: server) && !activeProductIDs.isDisjoint(with: ProPlan.productIDs)
    }
}

/// The paywall's words that must be exactly right (Guideline 3.1.2).
public enum PaywallTerms {
    /// The auto-renewal terms under the plans. A free trial is promised only when the App Store
    /// said this Apple ID is eligible (`true`); unknown or not eligible means paying now.
    public static func renewal(price: String, period: String, trial: String?, trialEligible: Bool?) -> String {
        var text: String
        if let trial, trialEligible == true {
            text = "\(trial)，试用结束后按 \(price) / \(period) 自动续期并从你的 Apple 账户扣款。"
        } else {
            text = "订阅按 \(price) / \(period) 自动续期，确认购买后将从你的 Apple 账户扣款。"
        }
        text += "除非在当前周期结束前至少 24 小时关闭自动续期，否则订阅将按相同价格自动续订，并在当前周期结束前 24 小时内扣款。"
        text += "你可以随时在 App Store 的账户设置里管理或取消订阅。"
        return text
    }

    /// Whether to show the trial label and the 「开始免费试用」 button.
    public static func showsTrial(hasFreeTrialOffer: Bool, eligible: Bool?) -> Bool {
        hasFreeTrialOffer && eligible == true
    }

    /// The member card's line about the current period; renewal is mentioned only when known.
    public static func period(endsOn date: String, willAutoRenew: Bool?) -> String {
        switch willAutoRenew {
        case true?: "当前周期到 \(date)，到期后自动续期"
        case false?: "当前周期到 \(date)，到期后不再自动续期"
        case nil: "当前周期到 \(date)"
        }
    }
}

/// Links every paywall, the welcome screen and Settings show (App Store Guideline 3.1.2, 5.1.1).
///
/// Always the official site, also in developer builds pointed at another server, because that is
/// what App Review reads.
public enum LegalLinks {
    public static let site = URL(string: "https://coach.apemind.ai")!
    /// The bilingual policy page the site serves (COCH-42).
    public static let privacyPolicy = site.appending(path: "privacy")
    /// The terms of service, which are the app's end user license agreement (COCH-50).
    public static let termsOfUse = site.appending(path: "terms")
    /// Help and contact (COCH-50); App Store Connect's support URL points here too.
    public static let support = site.appending(path: "support")

    /// Every link above, for the checks that keep them on the official site.
    public static let all: [URL] = [privacyPolicy, termsOfUse, support]
}
