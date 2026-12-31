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

@Test func serverNotReadyKeepsTheTransactionUnfinished() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    #expect(m.handle(.syncFinished(.serverNotReady)) == [])
    #expect(!m.isPro)
    #expect(m.failure == .syncDeferred)
    // the store refresh after it reports what the server said: still not Pro
    m.handle(.entitlementChanged(isPro: false))
    #expect(m.failure == .syncDeferred)
    #expect(m.phase != .subscribed)
    // restore against the same server: still waiting, never subscribed
    var restoring = ready()
    restoring.handle(.restoreTapped)
    #expect(restoring.handle(.restoreFound(.serverNotReady)) == [])
    restoring.handle(.entitlementChanged(isPro: false))
    #expect(restoring.failure == .syncDeferred)
}

@Test func serverTroubleKeepsTheTransactionForARetry() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    #expect(m.handle(.syncFinished(.retryLater(status: 503))) == [])
    #expect(m.failure == .syncDeferred)
    #expect(!m.isPro)
    // the store refresh right after must not turn a failed sync into Pro
    m.handle(.entitlementChanged(isPro: false))
    #expect(m.failure == .syncDeferred)
    // StoreKit hands it back (Transaction.updates / unfinished); this time it lands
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

@Test func anotherAccountsSubscriptionIsSaidPlainly() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    #expect(m.handle(.syncFinished(.belongsToAnotherAccount)) == [])
    #expect(m.failure == .belongsToAnotherAccount)
    #expect(m.failure?.message.contains("另一个账号") == true)
    #expect(!m.isPro)
}

@Test func rejectedSubscriptionPromisesNothing() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    #expect(m.handle(.syncFinished(.rejected)) == [])
    #expect(m.failure == .rejected)
    #expect(m.failure?.message.contains("自动") == false)
    var restoring = ready()
    restoring.handle(.restoreTapped)
    #expect(restoring.handle(.restoreFound(.rejected)) == [])
    #expect(restoring.failure == .rejected)
}

@Test func serverThatSaysNoIsNotProAndNotFinished() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    #expect(m.handle(.syncFinished(.synced(free))) == [])
    #expect(!m.isPro)
    #expect(m.failure == .notActivated)
}

@Test func backgroundFailuresDoNotTouchTheScreen() {
    var m = ready()
    for outcome in [SubscriptionSyncOutcome.serverNotReady, .needsSignIn, .belongsToAnotherAccount, .rejected, .retryLater(status: 503)] {
        #expect(m.handle(.backgroundUpdate(outcome)) == [])
        #expect(m.phase == .ready)
        #expect(!m.isPro)
    }
}

@Test func resetStartsOverForAnotherAccount() {
    var m = purchasing()
    m.handle(.purchaseVerified(productID: monthly))
    m.handle(.syncFinished(.synced(pro)))
    m.handle(.reset)
    #expect(m == SubscriptionStateMachine())
    #expect(!m.isPro)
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
        .productsUnavailable, .unverified, .purchaseFailed, .syncDeferred, .notActivated, .belongsToAnotherAccount,
        .rejected, .needsSignIn, .nothingToRestore, .restoreFailed,
    ]
    for failure in all {
        #expect(!failure.message.isEmpty)
        for word in ["StoreKit", "JWS", "server", "API", "HTTP", "404"] { #expect(!failure.message.contains(word)) }
    }
}
