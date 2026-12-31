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

@Test func syncOutcomeFollowsTheServerContract() {
    let synced = SubscriptionSyncOutcome.interpret(status: 200, data: proBody)
    guard case .synced(let e) = synced else {
        Issue.record("expected synced")
        return
    }
    #expect(e.isPro)
    #expect(SubscriptionSyncOutcome.interpret(status: 401, data: Data()) == .needsSignIn)
    #expect(SubscriptionSyncOutcome.interpret(status: 403, data: Data()) == .belongsToAnotherAccount)
    #expect(SubscriptionSyncOutcome.interpret(status: 409, data: Data()) == .belongsToAnotherAccount)
    #expect(SubscriptionSyncOutcome.interpret(status: 422, data: Data()) == .rejected)
    for status in [404, 405, 501] {
        #expect(SubscriptionSyncOutcome.interpret(status: status, data: Data()) == .serverNotReady)
    }
    for status in [0, 429, 500, 503] {
        #expect(SubscriptionSyncOutcome.interpret(status: status, data: Data()) == .retryLater(status: status))
    }
    #expect(SubscriptionSyncOutcome.interpret(status: 200, data: json("nope")) == .retryLater(status: 200))
}

@Test func onlyAConfirmedProDeliveryFinishes() {
    let free = Entitlement(plan: "free", isPro: false, dailyVoiceMinutes: 15, usedVoiceMinutes: 0, remainingVoiceMinutes: 15)
    let pro = Entitlement(plan: "pro", isPro: true, dailyVoiceMinutes: 120, usedVoiceMinutes: 0, remainingVoiceMinutes: 120)
    #expect(SubscriptionSyncOutcome.synced(pro).finishesTransaction)
    let kept: [SubscriptionSyncOutcome] = [
        .synced(free), .serverNotReady, .needsSignIn, .belongsToAnotherAccount, .rejected, .retryLater(status: 503),
    ]
    for outcome in kept { #expect(!outcome.finishesTransaction) }
}

@Test func restoreKeepsTheBestResult() {
    let pro = Entitlement(plan: "pro", isPro: true, dailyVoiceMinutes: 120, usedVoiceMinutes: 0, remainingVoiceMinutes: 120)
    var best: SubscriptionSyncOutcome?
    for next in [SubscriptionSyncOutcome.retryLater(status: 503), .synced(pro), .rejected, .retryLater(status: 0)] {
        best = SubscriptionSyncOutcome.preferred(best, next)
    }
    #expect(best == .synced(pro))
    #expect(SubscriptionSyncOutcome.preferred(.retryLater(status: 503), .belongsToAnotherAccount) == .belongsToAnotherAccount)
    #expect(SubscriptionSyncOutcome.preferred(nil, .rejected) == .rejected)
}

@Test func revocationFinishesOnlyAfterTheServerDroppedPro() {
    let free = Entitlement(plan: "free", isPro: false, dailyVoiceMinutes: 15, usedVoiceMinutes: 0, remainingVoiceMinutes: 15)
    let pro = Entitlement(plan: "pro", isPro: true, dailyVoiceMinutes: 120, usedVoiceMinutes: 0, remainingVoiceMinutes: 120)
    #expect(RevocationSync.finishes(outcome: .rejected, afterwards: .known(free)))
    #expect(!RevocationSync.finishes(outcome: .rejected, afterwards: .known(pro)))
    #expect(!RevocationSync.finishes(outcome: .rejected, afterwards: .failed(status: 503)))
    #expect(!RevocationSync.finishes(outcome: .rejected, afterwards: .unavailable))
    #expect(!RevocationSync.finishes(outcome: .retryLater(status: 503), afterwards: .known(free)))
    #expect(!RevocationSync.finishes(outcome: .needsSignIn, afterwards: .known(free)))
    #expect(!RevocationSync.finishes(outcome: .serverNotReady, afterwards: .known(free)))
}

@Test func sessionTooManyRequestsTellsRateLimitFromUsedUpMinutes() {
    #expect(SessionTooManyRequests.classify(body: json(#"{"detail":"daily voice minutes used up"}"#)) == .dailyMinutesUsedUp)
    #expect(SessionTooManyRequests.classify(body: json(#"{"detail":"too many requests, try again later"}"#)) == .rateLimited)
    // anything unreadable never offers Pro
    #expect(SessionTooManyRequests.classify(body: Data()) == .rateLimited)
    #expect(SessionTooManyRequests.classify(body: json(#"{"detail":["x"]}"#)) == .rateLimited)
}

@Test func paywallTermsPromiseATrialOnlyWhenEligible() {
    let eligible = PaywallTerms.renewal(price: "¥128", period: "年", trial: "免费试用 1 周", trialEligible: true)
    #expect(eligible.contains("试用结束后按 ¥128 / 年 自动续期"))
    #expect(!eligible.contains("确认购买后将从你的 Apple 账户扣款"))
    for unknown in [false, nil] as [Bool?] {
        let text = PaywallTerms.renewal(price: "¥128", period: "年", trial: "免费试用 1 周", trialEligible: unknown)
        #expect(!text.contains("试用"))
        #expect(text.contains("确认购买后将从你的 Apple 账户扣款"))
    }
    #expect(PaywallTerms.showsTrial(hasFreeTrialOffer: true, eligible: true))
    #expect(!PaywallTerms.showsTrial(hasFreeTrialOffer: true, eligible: nil))
    #expect(!PaywallTerms.showsTrial(hasFreeTrialOffer: true, eligible: false))
    #expect(!PaywallTerms.showsTrial(hasFreeTrialOffer: false, eligible: true))
}

@Test func memberCardMentionsRenewalOnlyWhenKnown() {
    #expect(PaywallTerms.period(endsOn: "2027年2月1日", willAutoRenew: nil) == "当前周期到 2027年2月1日")
    #expect(PaywallTerms.period(endsOn: "D", willAutoRenew: true).contains("自动续期"))
    #expect(PaywallTerms.period(endsOn: "D", willAutoRenew: false).contains("不再自动续期"))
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

@Test func proFollowsTheCurrentAccountsServer() {
    let free = Entitlement(plan: "free", isPro: false, dailyVoiceMinutes: 15, usedVoiceMinutes: 0, remainingVoiceMinutes: 15)
    let pro = Entitlement(plan: "pro", isPro: true, dailyVoiceMinutes: 120, usedVoiceMinutes: 0, remainingVoiceMinutes: 120)
    let local: Set<String> = [ProPlan.monthly.productID]
    // the server's Pro always counts
    #expect(ProStatus.isPro(server: pro, serverHasMemberships: true, isSignedIn: true, activeProductIDs: []))
    // a server that says free (or failed, or another account) beats this Apple ID's subscription
    #expect(!ProStatus.isPro(server: free, serverHasMemberships: true, isSignedIn: true, activeProductIDs: local))
    #expect(!ProStatus.isPro(server: nil, serverHasMemberships: true, isSignedIn: true, activeProductIDs: local))
    // a server without memberships (404): the App Store's record, signed in only
    #expect(ProStatus.isPro(server: nil, serverHasMemberships: false, isSignedIn: true, activeProductIDs: local))
    #expect(!ProStatus.isPro(server: nil, serverHasMemberships: false, isSignedIn: false, activeProductIDs: local))
    #expect(!ProStatus.isPro(server: nil, serverHasMemberships: false, isSignedIn: true, activeProductIDs: ["com.other"]))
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
    let pro = Entitlement(plan: "pro", isPro: true, dailyVoiceMinutes: 120, usedVoiceMinutes: 0, remainingVoiceMinutes: 120)
    let service = FakeEntitlementService(lookup: .known(pro), outcome: .synced(pro))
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
    #expect(await service.fetchEntitlement() == .known(pro))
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
