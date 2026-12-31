import CoachKit
import Foundation

/// `EntitlementService` over the signed-in session (COCH-46): `GET /v1/me/entitlement` with the
/// current credentials, `POST /v1/me/subscription/apple` with the Bearer token. A 401 with a
/// session refreshes once (`AppSettings.perform`). Nothing here logs a token or a transaction.
struct AppEntitlementClient: EntitlementService {
    func fetchEntitlement() async -> EntitlementLookup {
        let settings = await AppSettings.shared
        guard await settings.isConfigured, let base = await settings.serverURL else { return .signedOut }
        do {
            let (data, status) = try await settings.perform { credentials in
                EntitlementAPI.entitlementRequest(base: base, credentials: credentials)
            }
            return EntitlementLookup.interpret(status: status, data: data)
        } catch {
            return .failed(status: 0)
        }
    }

    func syncAppleTransaction(signedTransaction: String) async -> SubscriptionSyncOutcome {
        let settings = await AppSettings.shared
        // subscriptions belong to an Apple account; the invite code alone cannot hold one
        guard await settings.isSignedIn, let base = await settings.serverURL else { return .needsSignIn }
        do {
            let (data, status) = try await settings.perform { credentials in
                try EntitlementAPI.appleSubscriptionRequest(
                    base: base, credentials: credentials, signedTransaction: signedTransaction
                )
            }
            let outcome = SubscriptionSyncOutcome.interpret(status: status, data: data)
            diag("billing", "subscription sync answered \(status)")
            return outcome
        } catch {
            diag("billing", "subscription sync did not reach the server")
            return .retryLater(status: 0)
        }
    }
}
