import Foundation
import Testing

@testable import CoachKit

private func json(_ text: String) -> Data { Data(text.utf8) }

private let proBody = json(#"""
{"plan":"pro","is_pro":true,"daily_voice_minutes":120,"used_voice_minutes":12.5,
 "remaining_voice_minutes":107.5,"product_id":"com.earayu.coachw.pro.yearly",
 "expires_at":"2027-12-31T08:00:00Z"}
"""#)

@Test func decodesTheEntitlementContract() throws {
    let e = try JSONDecoder().decode(Entitlement.self, from: proBody)
    #expect(e.plan == "pro")
    #expect(e.isPro)
    #expect(e.dailyVoiceMinutes == 120)
    #expect(e.usedVoiceMinutes == 12.5)
    #expect(e.remainingVoiceMinutes == 107.5)
    #expect(e.remainingWholeMinutes == 107)
    #expect(e.productID == ProPlan.yearly.productID)
    #expect(e.expiresDate == ISO8601DateFormatter().date(from: "2027-12-31T08:00:00Z"))
    #expect(abs(e.usedFraction - 12.5 / 120) < 0.0001)
}

@Test func decodesAFreePlanWithNulls() throws {
    let e = try JSONDecoder().decode(Entitlement.self, from: json(#"""
    {"plan":"free","is_pro":false,"daily_voice_minutes":15,"used_voice_minutes":15,
     "remaining_voice_minutes":0,"product_id":null,"expires_at":null}
    """#))
    #expect(!e.isPro)
    #expect(e.productID == nil)
    #expect(e.expiresDate == nil)
    #expect(e.usedFraction == 1)
}

@Test func missingFieldsReadAsFree() throws {
    let e = try JSONDecoder().decode(Entitlement.self, from: json(#"{"plan":"pro"}"#))
    #expect(e.isPro)
    #expect(e.dailyVoiceMinutes == 0)
    let empty = try JSONDecoder().decode(Entitlement.self, from: json("{}"))
    #expect(!empty.isPro && empty.plan == "free")
    #expect(empty.usedFraction == 0)
}

@Test func fractionalSecondsExpiryParses() throws {
    let e = Entitlement(plan: "pro", isPro: true, dailyVoiceMinutes: 1, usedVoiceMinutes: 0,
                        remainingVoiceMinutes: 1, expiresAt: "2027-01-31T00:00:00.250Z")
    #expect(e.expiresDate != nil)
}

@Test func lookupDegradesQuietlyWhenTheServerHasNoMemberships() {
    #expect(EntitlementLookup.interpret(status: 404, data: json(#"{"detail":"Not Found"}"#)) == .unavailable)
    #expect(EntitlementLookup.interpret(status: 405, data: Data()) == .unavailable)
    #expect(EntitlementLookup.interpret(status: 401, data: Data()) == .signedOut)
    #expect(EntitlementLookup.interpret(status: 500, data: Data()) == .failed(status: 500))
    #expect(EntitlementLookup.interpret(status: 200, data: json("not json")) == .failed(status: 200))
    guard case .known(let e) = EntitlementLookup.interpret(status: 200, data: proBody) else {
        Issue.record("expected an entitlement")
        return
    }
    #expect(e.isPro)
}

@Test func syncOutcomeDecidesWhetherToFinish() {
    let synced = SubscriptionSyncOutcome.interpret(status: 200, data: proBody)
    guard case .synced(let e) = synced else {
        Issue.record("expected synced")
        return
    }
    #expect(e.isPro)
    #expect(synced.finishesTransaction)
    #expect(SubscriptionSyncOutcome.interpret(status: 404, data: Data()) == .serverNotReady)
    #expect(SubscriptionSyncOutcome.serverNotReady.finishesTransaction)
    #expect(SubscriptionSyncOutcome.interpret(status: 401, data: Data()) == .needsSignIn)
    #expect(!SubscriptionSyncOutcome.needsSignIn.finishesTransaction)
    #expect(SubscriptionSyncOutcome.interpret(status: 503, data: Data()) == .retryLater(status: 503))
    #expect(SubscriptionSyncOutcome.interpret(status: 400, data: Data()) == .retryLater(status: 400))
    #expect(!SubscriptionSyncOutcome.retryLater(status: 503).finishesTransaction)
}

@Test func requestsCarryCredentialsAndTheSignedTransaction() throws {
    let base = URL(string: "https://coach.apemind.ai/some/path?x=1")!
    let bearer = AuthCredentials.bearer(accessToken: "tok", athleteID: "a1")
    let get = EntitlementAPI.entitlementRequest(base: base, credentials: bearer)
    #expect(get.httpMethod == "GET")
    #expect(get.url?.absoluteString == "https://coach.apemind.ai/v1/me/entitlement")
    #expect(get.value(forHTTPHeaderField: "Authorization") == "Bearer tok")

    let legacy = AuthCredentials.legacy(LegacyCredentials(inviteCode: "code", athleteID: "a2"))
    let invite = EntitlementAPI.entitlementRequest(base: base, credentials: legacy)
    #expect(invite.value(forHTTPHeaderField: "Authorization") == nil)
    #expect(invite.value(forHTTPHeaderField: ProfileAPI.inviteHeader) == "code")

    let post = try EntitlementAPI.appleSubscriptionRequest(base: base, credentials: bearer, signedTransaction: "eyJ.jws.sig")
    #expect(post.httpMethod == "POST")
    #expect(post.url?.path == "/v1/me/subscription/apple")
    let body = try JSONSerialization.jsonObject(with: post.httpBody ?? Data()) as? [String: String]
    #expect(body == ["signed_transaction": "eyJ.jws.sig"])
}

@Test func proComesFromTheServerOrAnActiveSubscription() {
    let free = Entitlement(plan: "free", isPro: false, dailyVoiceMinutes: 15, usedVoiceMinutes: 0, remainingVoiceMinutes: 15)
    let pro = Entitlement(plan: "pro", isPro: true, dailyVoiceMinutes: 120, usedVoiceMinutes: 0, remainingVoiceMinutes: 120)
    #expect(!ProStatus.isPro(server: nil, activeProductIDs: []))
    #expect(!ProStatus.isPro(server: free, activeProductIDs: ["com.other.app"]))
    #expect(ProStatus.isPro(server: pro, activeProductIDs: []))
    #expect(ProStatus.isPro(server: nil, activeProductIDs: [ProPlan.monthly.productID]))
    #expect(ProStatus.isPro(server: free, activeProductIDs: [ProPlan.yearly.productID]))
}

@Test func productIDsMatchTheStoreKitConfiguration() {
    #expect(ProPlan.productIDs == ["com.earayu.coachw.pro.monthly", "com.earayu.coachw.pro.yearly"])
    #expect(ProPlan.preferred == .yearly)
}

/// A fake client: the whole contract runs without a network or the App Store.
private actor FakeEntitlementService: EntitlementService {
    var lookup: EntitlementLookup
    var outcome: SubscriptionSyncOutcome
    private(set) var synced: [String] = []

    init(lookup: EntitlementLookup, outcome: SubscriptionSyncOutcome) {
        self.lookup = lookup
        self.outcome = outcome
    }

    func fetchEntitlement() async -> EntitlementLookup { lookup }
    func syncAppleTransaction(signedTransaction: String) async -> SubscriptionSyncOutcome {
        synced.append(signedTransaction)
        return outcome
    }
}

@Test func purchaseFlowAgainstAFakeServer() async {
    let service = FakeEntitlementService(lookup: .unavailable, outcome: .serverNotReady)
    var machine = SubscriptionStateMachine()
    machine.handle(.loadProducts)
    machine.handle(.productsLoaded(count: 2))
    #expect(machine.handle(.purchaseTapped(productID: ProPlan.yearly.productID)) == [.purchase(productID: ProPlan.yearly.productID)])
    #expect(machine.handle(.purchaseVerified(productID: ProPlan.yearly.productID)) == [.syncTransaction(productID: ProPlan.yearly.productID)])
    let outcome = await service.syncAppleTransaction(signedTransaction: "jws")
    #expect(machine.handle(.syncFinished(outcome)) == [.finishTransaction])
    #expect(machine.isPro)
    #expect(machine.phase == .subscribed)
    #expect(await service.synced == ["jws"])
    #expect(await service.fetchEntitlement() == .unavailable)
}

@Test func legalLinksAreTheOfficialPages() {
    #expect(LegalLinks.privacyPolicy.absoluteString == "https://coach.apemind.ai/privacy")
    #expect(LegalLinks.termsOfUse.scheme == "https")
}

/// The local StoreKit configuration (`apple/CoachW.storekit`) offers exactly the plans the app
/// asks the App Store for, as auto-renewable subscriptions in one group.
@Test func storeKitConfigurationMatchesTheProPlans() throws {
    let url = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().appending(path: "CoachW.storekit")
    let root = try #require(try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
    let groups = try #require(root["subscriptionGroups"] as? [[String: Any]])
    #expect(groups.count == 1)
    let subs = try #require(groups.first?["subscriptions"] as? [[String: Any]])
    #expect(Set(subs.compactMap { $0["productID"] as? String }) == Set(ProPlan.productIDs))
    #expect(subs.allSatisfy { $0["type"] as? String == "RecurringSubscription" })
    let periods = Dictionary(uniqueKeysWithValues: subs.compactMap { sub -> (String, String)? in
        guard let id = sub["productID"] as? String, let period = sub["recurringSubscriptionPeriod"] as? String else { return nil }
        return (id, period)
    })
    #expect(periods[ProPlan.monthly.productID] == "P1M")
    #expect(periods[ProPlan.yearly.productID] == "P1Y")
}
