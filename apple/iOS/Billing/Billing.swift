import CoachKit
import Foundation
import Observation
import StoreKit

/// Pro membership with StoreKit 2 (COCH-46). The flow itself lives in CoachKit's
/// `SubscriptionStateMachine`; this class performs its effects:
///
/// - `Product.products(for:)` for the two plans in `ProPlan` (`apple/CoachW.storekit` locally),
///   with each plan's intro-offer eligibility;
/// - `product.purchase()`, then the verified transaction's `jwsRepresentation` goes to
///   `POST /v1/me/subscription/apple`, and `finish()` only once the server confirmed Pro;
/// - `Transaction.updates` for renewals, Ask to Buy, purchases made elsewhere and refunds;
/// - `Transaction.unfinished` at launch and sign-in, so a transaction left by a signed-out
///   launch or a passing 503 is delivered in this session, not the next;
/// - `AppStore.sync()` + `Transaction.currentEntitlements` for 「恢复购买」.
///
/// Only the current account's server entitlement makes someone Pro (`ProStatus`). Every result that comes
/// back after an `await` is dropped when the account changed meanwhile (`accountGeneration`).
@MainActor
@Observable
final class Billing {
    static let shared = Billing()

    private(set) var products: [Product] = []
    /// Per product id: whether this Apple ID may take the free trial; missing = unknown.
    private(set) var introEligibility: [String: Bool] = [:]
    /// Whether the active subscription renews; nil while unknown.
    private(set) var willAutoRenew: Bool?
    /// The server's word on the plan; nil until known, and when the server has no memberships.
    private(set) var entitlement: Entitlement?
    /// Whether the server answers `/v1/me/entitlement` at all (false on a 404).
    private(set) var serverHasMemberships = true
    /// Active, verified, unrevoked Pro products this Apple ID holds.
    private(set) var activeProductIDs: Set<String> = []
    private(set) var machine = SubscriptionStateMachine()

    /// Only what the current account's server confirmed (COCH-47 round 2).
    var isPro: Bool { ProStatus.isPro(server: entitlement) }

    /// This Apple ID has an active Pro subscription the server has not confirmed yet (a server
    /// without memberships, a sync still to retry). Shown as "waiting to sync", never as Pro.
    var hasLocalSubscription: Bool {
        ProStatus.hasUnconfirmedLocalSubscription(server: entitlement, activeProductIDs: activeProductIDs)
    }

    @ObservationIgnored private let service: EntitlementService
    @ObservationIgnored private var updates: Task<Void, Never>?
    @ObservationIgnored private var started = false
    /// Bumped on every account change; results from an older account are never written back.
    @ObservationIgnored private var accountGeneration: UInt64 = 0

    private init(service: EntitlementService = AppEntitlementClient()) {
        self.service = service
    }

    /// At launch: listen for transactions first, so none that arrives meanwhile is missed.
    func start() {
        guard !started else { return }
        started = true
        updates = Task.detached { [weak self] in
            for await verification in Transaction.updates {
                await self?.deliver(verification, origin: .update)
            }
        }
        Task {
            let gen = accountGeneration
            await refreshEntitlement()
            await refreshStoreEntitlements()
            guard gen == accountGeneration else { return }
            await deliverUnfinished()
        }
    }

    /// Another account (or none): forget everything the old one had and ask again; a signed-in
    /// account also gets the transactions still waiting for delivery.
    func accountChanged() {
        accountGeneration &+= 1
        entitlement = nil
        serverHasMemberships = true
        willAutoRenew = nil
        machine = SubscriptionStateMachine()
        let gen = accountGeneration
        Task {
            await refreshEntitlement()
            await refreshStoreEntitlements()
            guard gen == accountGeneration, AppSettings.shared.isSignedIn else { return }
            await deliverUnfinished()
        }
    }

    // MARK: Products

    func loadProducts() async {
        guard !apply(.loadProducts).isEmpty else { return }
        let gen = accountGeneration
        do {
            let loaded = try await Product.products(for: ProPlan.productIDs)
            var eligibility: [String: Bool] = [:]
            for product in loaded {
                if let subscription = product.subscription {
                    eligibility[product.id] = await subscription.isEligibleForIntroOffer
                }
            }
            guard gen == accountGeneration else { return }
            let order = [ProPlan.preferred.productID] + ProPlan.productIDs
            products = loaded.sorted {
                (order.firstIndex(of: $0.id) ?? .max) < (order.firstIndex(of: $1.id) ?? .max)
            }
            introEligibility = eligibility
            apply(.productsLoaded(count: products.count))
        } catch {
            guard gen == accountGeneration else { return }
            diag("billing", "products did not load")
            apply(.productsFailed)
        }
    }

    // MARK: Purchase

    func purchase(_ product: Product) async {
        guard !apply(.purchaseTapped(productID: product.id)).isEmpty else { return }
        let gen = accountGeneration
        diag("billing", "purchase started")
        var options: Set<Product.PurchaseOption> = []
        // ties the App Store transaction to the account (the server accepts its user id)
        if let id = AppSettings.shared.session?.userID, let uuid = UUID(uuidString: id) {
            options.insert(.appAccountToken(uuid))
        }
        let result: Product.PurchaseResult
        do {
            result = try await product.purchase(options: options)
        } catch {
            guard gen == accountGeneration else { return }
            diag("billing", "purchase failed")
            apply(.purchaseFailed)
            return
        }
        // another account meanwhile: the transaction stays unfinished for the sweep
        guard gen == accountGeneration else { return }
        switch result {
        case .success(let verification):
            switch verification {
            case .verified(let transaction):
                apply(.purchaseVerified(productID: transaction.productID))
                await sync(verification, transaction: transaction, generation: gen) { .syncFinished($0) }
            case .unverified:
                diag("billing", "purchase not verified")
                apply(.purchaseUnverified)
            }
        case .userCancelled:
            apply(.purchaseCancelled)
        case .pending:
            diag("billing", "purchase pending")
            apply(.purchasePending)
        @unknown default:
            apply(.purchaseFailed)
        }
        guard gen == accountGeneration else { return }
        await refreshStoreEntitlements()
    }

    // MARK: Restore

    func restore() async {
        guard !apply(.restoreTapped).isEmpty else { return }
        let gen = accountGeneration
        diag("billing", "restore started")
        do {
            try await AppStore.sync()
        } catch {
            guard gen == accountGeneration else { return }
            diag("billing", "restore: App Store sync failed")
            apply(.restoreFailed)
            return
        }
        var best: SubscriptionSyncOutcome?
        for await verification in Transaction.currentEntitlements {
            guard gen == accountGeneration else { return }
            guard case .verified(let transaction) = verification, Self.isActivePro(transaction) else { continue }
            let outcome = await service.syncAppleTransaction(signedTransaction: verification.jwsRepresentation)
            guard gen == accountGeneration else { return }
            record(outcome)
            // each delivered transaction is finished on its own
            if outcome.finishesTransaction { await transaction.finish() }
            // a later failure never hides an earlier confirmed Pro
            best = SubscriptionSyncOutcome.preferred(best, outcome)
        }
        guard gen == accountGeneration else { return }
        await refreshStoreEntitlements()
        guard gen == accountGeneration else { return }
        if let best {
            apply(.restoreFound(best))
        } else {
            apply(.restoreFoundNothing)
            await refreshEntitlement()
        }
    }

    func dismissError() { apply(.dismissError) }

    // MARK: Entitlement

    func refreshEntitlement() async {
        let gen = accountGeneration
        let lookup = await service.fetchEntitlement()
        guard gen == accountGeneration else { return }
        switch lookup {
        case .known(let entitlement):
            self.entitlement = entitlement
            serverHasMemberships = true
        case .unavailable:
            // a server before memberships: everyone as before, quietly
            entitlement = nil
            serverHasMemberships = false
        case .signedOut:
            entitlement = nil
        case .failed:
            break
        }
        apply(.entitlementChanged(isPro: isPro))
    }

    /// What the App Store says this Apple ID holds right now, and whether it renews.
    func refreshStoreEntitlements() async {
        let gen = accountGeneration
        var active: Set<String> = []
        var renews: Bool?
        for await verification in Transaction.currentEntitlements {
            guard case .verified(let transaction) = verification, Self.isActivePro(transaction) else { continue }
            active.insert(transaction.productID)
        }
        if let product = products.first(where: { active.contains($0.id) }) ?? products.first,
           let statuses = try? await product.subscription?.status {
            for status in statuses {
                guard case .verified(let transaction) = status.transaction, active.contains(transaction.productID),
                      case .verified(let renewal) = status.renewalInfo
                else { continue }
                renews = renewal.willAutoRenew
            }
        }
        guard gen == accountGeneration else { return }
        activeProductIDs = active
        willAutoRenew = renews
        apply(.entitlementChanged(isPro: isPro))
    }

    // MARK: Delivery

    private enum Origin {
        case update
        case unfinished
    }

    /// Transactions StoreKit still holds unfinished: a launch while signed out, a passing 503.
    private func deliverUnfinished() async {
        let gen = accountGeneration
        for await verification in Transaction.unfinished {
            guard gen == accountGeneration else { return }
            if case .verified(let transaction) = verification, !ProPlan.productIDs.contains(transaction.productID) {
                continue
            }
            await deliver(verification, origin: .unfinished)
        }
    }

    /// One transaction from `Transaction.updates` or `Transaction.unfinished`, through the same
    /// sync-then-confirm path as a purchase.
    private func deliver(_ verification: VerificationResult<Transaction>, origin: Origin) async {
        guard case .verified(let transaction) = verification else {
            diag("billing", "ignored an unverified transaction")
            return
        }
        guard ProPlan.productIDs.contains(transaction.productID) else { return }
        let gen = accountGeneration
        if transaction.revocationDate != nil {
            await revoke(verification, transaction: transaction, generation: gen)
        } else {
            await sync(verification, transaction: transaction, generation: gen) { .backgroundUpdate($0) }
        }
        guard gen == accountGeneration else { return }
        await refreshStoreEntitlements()
    }

    /// A refund or revocation: tell the server (it records it and answers 422), read the
    /// entitlement back, and finish only once Pro is off there. Offline, 5xx or signed out: keep
    /// it for the next try.
    private func revoke(_ verification: VerificationResult<Transaction>, transaction: Transaction, generation gen: UInt64) async {
        diag("billing", "subscription revoked by the App Store")
        let outcome = await service.syncAppleTransaction(signedTransaction: verification.jwsRepresentation)
        guard gen == accountGeneration else { return }
        let lookup = await service.fetchEntitlement()
        guard gen == accountGeneration else { return }
        if case .known(let entitlement) = lookup {
            self.entitlement = entitlement
            serverHasMemberships = true
        }
        apply(.entitlementChanged(isPro: isPro))
        if RevocationSync.finishes(outcome: outcome, afterwards: lookup) {
            await transaction.finish()
        } else {
            diag("billing", "revocation kept for a later try")
        }
    }

    /// Reports the signed transaction, feeds the answer to the machine and finishes the
    /// transaction only when the server confirmed Pro (unfinished ones come back: the retry).
    private func sync(
        _ verification: VerificationResult<Transaction>,
        transaction: Transaction,
        generation gen: UInt64,
        event: (SubscriptionSyncOutcome) -> SubscriptionStateMachine.Event
    ) async {
        let outcome = await service.syncAppleTransaction(signedTransaction: verification.jwsRepresentation)
        guard gen == accountGeneration else { return }
        record(outcome)
        let effects = apply(event(outcome))
        if effects.contains(.finishTransaction) {
            await transaction.finish()
        }
    }

    /// What a sync answer says about the server.
    private func record(_ outcome: SubscriptionSyncOutcome) {
        switch outcome {
        case .synced(let entitlement):
            self.entitlement = entitlement
            serverHasMemberships = true
        case .serverNotReady:
            serverHasMemberships = false
        case .needsSignIn, .belongsToAnotherAccount, .rejected, .retryLater:
            break
        }
    }

    private static func isActivePro(_ transaction: Transaction) -> Bool {
        guard ProPlan.productIDs.contains(transaction.productID), transaction.revocationDate == nil else { return false }
        if let expires = transaction.expirationDate, expires <= .now { return false }
        return true
    }

    @discardableResult
    private func apply(_ event: SubscriptionStateMachine.Event) -> [SubscriptionStateMachine.Effect] {
        machine.handle(event)
    }
}
