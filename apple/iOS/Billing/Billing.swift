import CoachKit
import Foundation
import Observation
import StoreKit

/// Pro membership with StoreKit 2 (COCH-46). The flow itself lives in CoachKit's
/// `SubscriptionStateMachine`; this class performs its effects:
///
/// - `Product.products(for:)` for the two plans in `ProPlan` (`apple/CoachW.storekit` locally);
/// - `product.purchase()`, then the verified transaction's `jwsRepresentation` goes to
///   `POST /v1/me/subscription/apple`, and only then `finish()`;
/// - `Transaction.updates` for renewals, Ask to Buy and purchases made elsewhere;
/// - `AppStore.sync()` + `Transaction.currentEntitlements` for 「恢复购买」.
///
/// The server's entitlement is the truth for voice minutes; an active App Store subscription
/// this device can see also counts as Pro, so a paying runner is never blocked by a server that
/// does not take subscriptions yet.
@MainActor
@Observable
final class Billing {
    static let shared = Billing()

    private(set) var products: [Product] = []
    /// The server's word on the plan; nil until known, and when the server has no memberships.
    private(set) var entitlement: Entitlement?
    /// Whether the server answers `/v1/me/entitlement` at all (false on a 404).
    private(set) var serverHasMemberships = true
    /// Active, verified, unrevoked Pro products this Apple ID holds.
    private(set) var activeProductIDs: Set<String> = []
    private(set) var machine = SubscriptionStateMachine()

    var isPro: Bool { ProStatus.isPro(server: entitlement, activeProductIDs: activeProductIDs) }

    @ObservationIgnored private let service: EntitlementService
    @ObservationIgnored private var updates: Task<Void, Never>?
    @ObservationIgnored private var started = false

    private init(service: EntitlementService = AppEntitlementClient()) {
        self.service = service
    }

    /// At launch: listen for transactions first, so none that arrives meanwhile is missed.
    func start() {
        guard !started else { return }
        started = true
        updates = Task.detached { [weak self] in
            for await verification in Transaction.updates {
                await self?.handleUpdate(verification)
            }
        }
        Task {
            await refreshStoreEntitlements()
            await refreshEntitlement()
        }
    }

    /// Another account (or none): forget the old one's plan and ask again.
    func accountChanged() {
        entitlement = nil
        serverHasMemberships = true
        apply(.entitlementChanged(isPro: isPro))
        Task { await refreshEntitlement() }
    }

    // MARK: Products

    func loadProducts() async {
        guard !apply(.loadProducts).isEmpty else { return }
        do {
            let loaded = try await Product.products(for: ProPlan.productIDs)
            products = loaded.sorted { lhs, rhs in
                // the preferred plan first, then the rest in ProPlan order
                let order = [ProPlan.preferred.productID] + ProPlan.productIDs
                return (order.firstIndex(of: lhs.id) ?? .max) < (order.firstIndex(of: rhs.id) ?? .max)
            }
            apply(.productsLoaded(count: products.count))
        } catch {
            diag("billing", "products did not load")
            apply(.productsFailed)
        }
    }

    // MARK: Purchase

    func purchase(_ product: Product) async {
        guard !apply(.purchaseTapped(productID: product.id)).isEmpty else { return }
        diag("billing", "purchase started")
        var options: Set<Product.PurchaseOption> = []
        // ties the App Store transaction to the account when its id is a UUID
        if let id = AppSettings.shared.session?.userID, let uuid = UUID(uuidString: id) {
            options.insert(.appAccountToken(uuid))
        }
        do {
            switch try await product.purchase(options: options) {
            case .success(let verification):
                switch verification {
                case .verified(let transaction):
                    apply(.purchaseVerified(productID: transaction.productID))
                    await sync(verification, transaction: transaction) { .syncFinished($0) }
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
        } catch {
            diag("billing", "purchase failed")
            apply(.purchaseFailed)
        }
        await refreshStoreEntitlements()
    }

    // MARK: Restore

    func restore() async {
        guard !apply(.restoreTapped).isEmpty else { return }
        diag("billing", "restore started")
        do {
            try await AppStore.sync()
        } catch {
            diag("billing", "restore: App Store sync failed")
            apply(.restoreFailed)
            return
        }
        var outcome: SubscriptionSyncOutcome?
        for await verification in Transaction.currentEntitlements {
            guard case .verified(let transaction) = verification,
                  ProPlan.productIDs.contains(transaction.productID),
                  transaction.revocationDate == nil
            else { continue }
            outcome = await service.syncAppleTransaction(signedTransaction: verification.jwsRepresentation)
        }
        await refreshStoreEntitlements()
        if let outcome {
            apply(.restoreFound(outcome))
            if case .synced(let entitlement) = outcome { self.entitlement = entitlement }
        } else {
            apply(.restoreFoundNothing)
            await refreshEntitlement()
        }
    }

    func dismissError() { apply(.dismissError) }

    // MARK: Entitlement

    func refreshEntitlement() async {
        switch await service.fetchEntitlement() {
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

    /// What the App Store says this Apple ID holds right now.
    func refreshStoreEntitlements() async {
        var active: Set<String> = []
        for await verification in Transaction.currentEntitlements {
            guard case .verified(let transaction) = verification,
                  transaction.revocationDate == nil,
                  ProPlan.productIDs.contains(transaction.productID)
            else { continue }
            if let expires = transaction.expirationDate, expires < .now { continue }
            active.insert(transaction.productID)
        }
        activeProductIDs = active
        apply(.entitlementChanged(isPro: isPro))
    }

    // MARK: Internals

    private func handleUpdate(_ verification: VerificationResult<Transaction>) async {
        guard case .verified(let transaction) = verification else {
            diag("billing", "ignored an unverified transaction update")
            return
        }
        guard ProPlan.productIDs.contains(transaction.productID) else {
            await transaction.finish()
            return
        }
        // a refund or revocation: nothing to report, the entitlement refresh drops Pro
        if transaction.revocationDate != nil {
            await transaction.finish()
        } else {
            await sync(verification, transaction: transaction) { .backgroundUpdate($0) }
        }
        await refreshStoreEntitlements()
    }

    /// Reports the signed transaction, feeds the answer to the machine and finishes the
    /// transaction only when the machine says so (unfinished ones come back: the retry).
    private func sync(
        _ verification: VerificationResult<Transaction>,
        transaction: Transaction,
        event: (SubscriptionSyncOutcome) -> SubscriptionStateMachine.Event
    ) async {
        let outcome = await service.syncAppleTransaction(signedTransaction: verification.jwsRepresentation)
        if case .synced(let entitlement) = outcome {
            self.entitlement = entitlement
            serverHasMemberships = true
        }
        if case .serverNotReady = outcome { serverHasMemberships = false }
        let effects = apply(event(outcome))
        if effects.contains(.finishTransaction) {
            await transaction.finish()
        }
    }

    @discardableResult
    private func apply(_ event: SubscriptionStateMachine.Event) -> [SubscriptionStateMachine.Effect] {
        machine.handle(event)
    }
}
