import Testing

@testable import CoachKit

private let monthly = ProPlan.monthly.productID
private let pro = Entitlement(plan: "pro", isPro: true, dailyVoiceMinutes: 120, usedVoiceMinutes: 0, remainingVoiceMinutes: 120)
private let free = Entitlement(plan: "free", isPro: false, dailyVoiceMinutes: 15, usedVoiceMinutes: 0, remainingVoiceMinutes: 15)

private func ready() -> SubscriptionStateMachine {
    var m = SubscriptionStateMachine()
    #expect(m.handle(.loadProducts) == [.fetchProducts])
    #expect(m.phase == .loadingProducts)
    m.handle(.productsLoaded(count: 2))
    #expect(m.phase == .ready)
    return m
}

private func purchasing() -> SubscriptionStateMachine {
    var m = ready()
    m.handle(.purchaseTapped(productID: monthly))
    return m
}

@Test func syncedPurchaseFinishesAndUnlocks() {
    var m = purchasing()
    #expect(m.isBusy)
    #expect(m.handle(.purchaseVerified(productID: monthly)) == [.syncTransaction(productID: monthly)])
    #expect(m.phase == .syncing(productID: monthly))
    #expect(m.handle(.syncFinished(.synced(pro))) == [.finishTransaction])
    #expect(m.phase == .subscribed)
    #expect(m.isPro)
}

@Test func serverNotReadyStillUnlocksFromTheAppStore() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    #expect(m.handle(.syncFinished(.serverNotReady)) == [.finishTransaction])
    #expect(m.isPro)
    #expect(m.phase == .subscribed)
}

@Test func serverTroubleKeepsTheTransactionForARetry() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    #expect(m.handle(.syncFinished(.retryLater(status: 503))) == [])
    #expect(m.failure == .syncDeferred)
    #expect(!m.isPro)
    // StoreKit hands it back through Transaction.updates; this time it lands
    #expect(m.handle(.backgroundUpdate(.synced(pro))) == [.finishTransaction])
    #expect(m.isPro)
    #expect(m.phase == .subscribed)
}

@Test func signedOutPurchaseAsksToSignInAndDoesNotFinish() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    #expect(m.handle(.syncFinished(.needsSignIn)) == [])
    #expect(m.failure == .needsSignIn)
}

@Test func serverThatSaysNoIsNotPro() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    #expect(m.handle(.syncFinished(.synced(free))) == [.finishTransaction])
    #expect(!m.isPro)
    #expect(m.failure == .syncDeferred)
}

@Test func cancelPendingUnverifiedAndFailed() {
    var cancelled = purchasing()
    cancelled.handle(.purchaseCancelled)
    #expect(cancelled.phase == .ready)
    #expect(!cancelled.isBusy)

    var pending = purchasing()
    pending.handle(.purchasePending)
    #expect(pending.phase == .pending)
    pending.handle(.backgroundUpdate(.synced(pro)))
    #expect(pending.phase == .subscribed)

    var unverified = purchasing()
    #expect(unverified.handle(.purchaseUnverified) == [])
    #expect(unverified.failure == .unverified)
    #expect(!unverified.isPro)

    var failed = purchasing()
    failed.handle(.purchaseFailed)
    #expect(failed.failure == .purchaseFailed)
    failed.handle(.dismissError)
    #expect(failed.phase == .ready)
}

@Test func secondTapWhileBusyDoesNothing() {
    var m = purchasing()
    #expect(m.handle(.purchaseTapped(productID: ProPlan.yearly.productID)) == [])
    #expect(m.handle(.restoreTapped) == [])
    #expect(m.phase == .purchasing(productID: monthly))
}

@Test func restoreFindsOrDoesNotFind() {
    var found = ready()
    #expect(found.handle(.restoreTapped) == [.restore])
    #expect(found.phase == .restoring)
    #expect(found.handle(.restoreFound(.synced(pro))) == [.finishTransaction])
    #expect(found.phase == .subscribed)

    var none = ready()
    none.handle(.restoreTapped)
    #expect(none.handle(.restoreFoundNothing) == [.refreshEntitlement])
    #expect(none.failure == .nothingToRestore)

    var broken = ready()
    broken.handle(.restoreTapped)
    broken.handle(.restoreFailed)
    #expect(broken.failure == .restoreFailed)
}

@Test func productsUnavailableIsAFailure() {
    var m = SubscriptionStateMachine()
    m.handle(.loadProducts)
    m.handle(.productsLoaded(count: 0))
    #expect(m.failure == .productsUnavailable)
    var failed = SubscriptionStateMachine()
    failed.handle(.loadProducts)
    failed.handle(.productsFailed)
    #expect(failed.failure == .productsUnavailable)
}

@Test func entitlementChangesFollowTheServer() {
    var m = ready()
    m.handle(.entitlementChanged(isPro: true))
    #expect(m.phase == .subscribed)
    m.handle(.entitlementChanged(isPro: false))
    #expect(m.phase == .ready)
    #expect(!m.isPro)
    let already = SubscriptionStateMachine(isPro: true)
    #expect(already.phase == .subscribed)
}

@Test func lateVerifiedResultIsStillSynced() {
    var m = ready()
    #expect(m.handle(.purchaseVerified(productID: monthly)) == [.syncTransaction(productID: monthly)])
    #expect(m.phase == .ready)
    m.handle(.syncFinished(.synced(pro)))
    #expect(m.isPro)
    #expect(m.phase == .subscribed)
}

@Test func failureMessagesAreRunnerFacing() {
    let all: [SubscriptionStateMachine.Failure] = [
        .productsUnavailable, .unverified, .purchaseFailed, .syncDeferred, .needsSignIn, .nothingToRestore, .restoreFailed,
    ]
    for failure in all {
        #expect(!failure.message.isEmpty)
        for word in ["StoreKit", "JWS", "server", "API", "HTTP", "404"] { #expect(!failure.message.contains(word)) }
    }
}
