import Foundation

/// The Pro paywall's purchase flow as a pure state machine (COCH-46), so every path a StoreKit 2
/// purchase can take is testable on macOS without the App Store:
///
/// products load → the runner buys → StoreKit verifies → the server syncs → the transaction is
/// finished, only once the server confirmed Pro. Every other answer keeps it unfinished, so
/// StoreKit hands it back and the next launch or sign-in tries again. Restoring runs `AppStore.sync()` and
/// syncs whatever current entitlement turns up.
///
/// The iOS side (`apple/iOS/Billing/`) only performs the effects and feeds the results back.
public struct SubscriptionStateMachine: Equatable, Sendable {
    public enum Phase: Equatable, Sendable {
        case idle
        case loadingProducts
        /// Products are on screen; nothing in flight.
        case ready
        /// The App Store purchase sheet is up for this product.
        case purchasing(productID: String)
        /// Verified by StoreKit, reporting to the server.
        case syncing(productID: String)
        /// `AppStore.sync()` and the current-entitlement sweep.
        case restoring
        /// Pro is on.
        case subscribed
        /// Ask to Buy or a payment that needs another step: it arrives later via `Transaction.updates`.
        case pending
        case failed(Failure)
    }

    public enum Failure: Equatable, Sendable {
        /// The App Store gave no products (no network, or not set up).
        case productsUnavailable
        /// StoreKit could not verify the transaction: never unlock on it.
        case unverified
        /// The purchase did not go through.
        case purchaseFailed
        /// Paid, but the server could not take it yet (offline, 5xx); it is tried again later.
        case syncDeferred
        /// The server answered without Pro; the purchase is kept and tried again.
        case notActivated
        /// 403 / 409: this Apple ID's subscription belongs to another account.
        case belongsToAnotherAccount
        /// 422: invalid, expired or revoked.
        case rejected
        /// Subscriptions belong to an account.
        case needsSignIn
        /// Restore found no active subscription for this Apple ID.
        case nothingToRestore
        case restoreFailed

        /// What the paywall says; plain words, nothing technical.
        public var message: String {
            switch self {
            case .productsUnavailable: "暂时连不上 App Store，稍后再试"
            case .unverified: "这笔购买没能通过 App Store 验证，没有扣款的话可以放心重试"
            case .purchaseFailed: "购买没有完成，请稍后再试"
            case .syncDeferred: "已购买成功，会员权益暂时没同步上，稍后会自动重试"
            case .notActivated: "购买已完成，但会员还没有生效，稍后会自动再试；也可以点「恢复购买」"
            case .belongsToAnotherAccount: "这个 Apple ID 的会员已绑定到另一个账号，请切换回原账号使用"
            case .rejected: "这笔订阅已失效或无法验证，如已扣款请在 App Store 查看订单"
            case .needsSignIn: "请先用 Apple 账号登录，会员会跟着你的账号走"
            case .nothingToRestore: "没有找到这个 Apple ID 下的有效会员"
            case .restoreFailed: "恢复购买没有完成，请稍后再试"
            }
        }
    }

    public enum Event: Equatable, Sendable {
        case loadProducts
        case productsLoaded(count: Int)
        case productsFailed
        case purchaseTapped(productID: String)
        /// StoreKit `.success(.verified)`.
        case purchaseVerified(productID: String)
        /// StoreKit `.success(.unverified)`.
        case purchaseUnverified
        case purchaseCancelled
        case purchasePending
        case purchaseFailed
        /// The server's answer to the signed transaction.
        case syncFinished(SubscriptionSyncOutcome)
        case restoreTapped
        /// The sweep after `AppStore.sync()` found an active subscription (and synced it).
        case restoreFound(SubscriptionSyncOutcome)
        case restoreFoundNothing
        case restoreFailed
        /// A renewal, Ask to Buy approval or another device's purchase came in through
        /// `Transaction.updates` and was synced.
        case backgroundUpdate(SubscriptionSyncOutcome)
        /// The server or the App Store says the runner is Pro (or no longer is).
        case entitlementChanged(isPro: Bool)
        /// Another account: start over.
        case reset
        case dismissError
    }

    /// What the iOS side has to do after a transition.
    public enum Effect: Equatable, Sendable {
        case fetchProducts
        case purchase(productID: String)
        case syncTransaction(productID: String)
        /// Mark the StoreKit transaction finished.
        case finishTransaction
        case restore
        case refreshEntitlement
    }

    public private(set) var phase: Phase = .idle
    /// Whether the runner is Pro, from the last entitlement or a successful purchase.
    public private(set) var isPro = false

    public init(isPro: Bool = false) {
        self.isPro = isPro
        phase = isPro ? .subscribed : .idle
    }

    /// Whether a buy or restore is in flight: the paywall disables its buttons.
    public var isBusy: Bool {
        switch phase {
        case .purchasing, .syncing, .restoring, .loadingProducts: true
        default: false
        }
    }

    public var failure: Failure? {
        if case .failed(let failure) = phase { return failure }
        return nil
    }

    @discardableResult
    public mutating func handle(_ event: Event) -> [Effect] {
        switch event {
        case .loadProducts:
            guard !isBusy else { return [] }
            if !isPro { phase = .loadingProducts }
            return [.fetchProducts]

        case .productsLoaded(let count):
            guard phase == .loadingProducts || phase == .idle else { return [] }
            phase = isPro ? .subscribed : (count > 0 ? .ready : .failed(.productsUnavailable))
            return []

        case .productsFailed:
            guard phase == .loadingProducts || phase == .idle else { return [] }
            phase = isPro ? .subscribed : .failed(.productsUnavailable)
            return []

        case .purchaseTapped(let productID):
            // one sheet at a time; a second tap while one is up does nothing
            guard !isBusy else { return [] }
            phase = .purchasing(productID: productID)
            return [.purchase(productID: productID)]

        case .purchaseVerified(let productID):
            guard case .purchasing(let current) = phase, current == productID else {
                // a late result for a purchase this screen no longer waits for: still sync it,
                // StoreKit only hands a verified transaction over once per call
                return [.syncTransaction(productID: productID)]
            }
            phase = .syncing(productID: productID)
            return [.syncTransaction(productID: productID)]

        case .purchaseUnverified:
            guard case .purchasing = phase else { return [] }
            phase = .failed(.unverified)
            return []

        case .purchaseCancelled:
            guard case .purchasing = phase else { return [] }
            phase = isPro ? .subscribed : .ready
            return []

        case .purchasePending:
            guard case .purchasing = phase else { return [] }
            phase = .pending
            return []

        case .purchaseFailed:
            guard case .purchasing = phase else { return [] }
            phase = .failed(.purchaseFailed)
            return []

        case .syncFinished(let outcome):
            let effects = Self.effects(for: outcome)
            guard case .syncing = phase else {
                applyQuietly(outcome)
                return effects
            }
            apply(outcome, deferred: .syncDeferred)
            return effects

        case .restoreTapped:
            guard !isBusy else { return [] }
            phase = .restoring
            return [.restore]

        case .restoreFound(let outcome):
            guard phase == .restoring else {
                applyQuietly(outcome)
                return Self.effects(for: outcome)
            }
            apply(outcome, deferred: .syncDeferred)
            return Self.effects(for: outcome)

        case .restoreFoundNothing:
            guard phase == .restoring else { return [] }
            phase = isPro ? .subscribed : .failed(.nothingToRestore)
            return [.refreshEntitlement]

        case .restoreFailed:
            guard phase == .restoring else { return [] }
            phase = isPro ? .subscribed : .failed(.restoreFailed)
            return []

        case .backgroundUpdate(let outcome):
            applyQuietly(outcome)
            if phase == .pending, isPro { phase = .subscribed }
            return Self.effects(for: outcome)

        case .entitlementChanged(let pro):
            isPro = pro
            if pro {
                if !isBusy { phase = .subscribed }
            } else if phase == .subscribed {
                phase = .ready
            }
            return []

        case .reset:
            self = SubscriptionStateMachine()
            return []

        case .dismissError:
            guard case .failed = phase else { return [] }
            phase = isPro ? .subscribed : .ready
            return []
        }
    }

    /// Finish only what the server took (or a server without subscriptions yet); everything
    /// else stays unfinished so StoreKit hands it back.
    private static func effects(for outcome: SubscriptionSyncOutcome) -> [Effect] {
        outcome.finishesTransaction ? [.finishTransaction] : []
    }

    private mutating func apply(_ outcome: SubscriptionSyncOutcome, deferred: Failure) {
        switch outcome {
        case .synced(let entitlement):
            isPro = entitlement.isPro
            // the server answered without Pro: say so instead of pretending
            phase = entitlement.isPro ? .subscribed : .failed(.notActivated)
        case .serverNotReady, .retryLater:
            // Pro follows `entitlementChanged` (the App Store's record only counts while the
            // server has no memberships); the transaction stays unfinished either way
            phase = isPro ? .subscribed : .failed(deferred)
        case .needsSignIn:
            phase = .failed(.needsSignIn)
        case .belongsToAnotherAccount:
            phase = .failed(.belongsToAnotherAccount)
        case .rejected:
            phase = .failed(.rejected)
        }
    }

    /// A result nobody on screen waits for: update Pro, keep the screen as it is.
    private mutating func applyQuietly(_ outcome: SubscriptionSyncOutcome) {
        switch outcome {
        case .synced(let entitlement):
            isPro = entitlement.isPro || isPro
        case .serverNotReady, .needsSignIn, .belongsToAnotherAccount, .rejected, .retryLater:
            return
        }
        if isPro, !isBusy, phase != .pending { phase = .subscribed }
    }
}
