import CoachKit
import Foundation
import WebKit

/// Sign in with Apple, sign-out and account deletion (COCH-41), against `POST /v1/auth/apple`,
/// `POST /v1/auth/logout` and `DELETE /v1/me` (COCH-39). Requests are built by CoachKit's
/// `AuthAPI`; the session lives in the Keychain behind `AppSettings.auth`.
@MainActor
enum AccountService {
    /// Signs in with what Apple handed over. A seed athlete's invite code and athlete id go along
    /// once, so the server moves their runs and public page to the account; once it has, the
    /// invite code is not needed any more and leaves the phone. A refusal (409, 403) changes
    /// nothing here: the invite code keeps working.
    @discardableResult
    static func signIn(
        identityToken: String, rawNonce: String, fullName: PersonNameComponents?, settings: AppSettings
    ) async throws -> AuthTokenResponse {
        let legacy = settings.legacyCredentials
        let accountBefore = settings.accountKey
        let request = try AuthAPI.appleSignInRequest(
            base: settings.apiBaseURL,
            identityToken: identityToken,
            rawNonce: rawNonce,
            displayName: AuthAPI.displayName(from: fullName),
            legacy: legacy
        )
        let response: AuthTokenResponse
        do {
            let (data, status) = try await URLSessionTransport().send(request)
            response = try AuthAPI.decodeSignIn(status: status, data: data)
        } catch let error as AuthError {
            diag("account", "apple sign-in refused: \(error), seed=\(legacy != nil)")
            throw error
        }
        let session = response.session(issuedAt: .now)
        let count = await settings.auth.install(session)
        settings.applySession(session, count)
        if settings.accountKey != accountBefore {
            // e.g. an invite account bound to Apple: the voice session belonged to the old key
            // and its consent does not carry over (COCH-54)
            await VoiceSession.shared.stop(discardOfflineSpeech: true)
        }
        if legacy != nil {
            // the account owns the runs now; the 「数据」 tab and coach switch over by account key
            settings.inviteCode = ""
        }
        diag("account", "signed in with apple, created=\(response.created ?? false) claimed=\(response.claimed ?? false) seed=\(legacy != nil)")
        return response
    }

    /// Ends the session on the server (best effort: offline, it simply runs out) and removes
    /// everything of the account from the phone.
    static func signOut(settings: AppSettings) async {
        if let current = await settings.auth.current,
           let request = try? AuthAPI.logoutRequest(base: settings.apiBaseURL, refreshToken: current.refreshToken) {
            _ = try? await URLSessionTransport().send(request)
        }
        let count = await settings.auth.clear()
        await endAccount(settings: settings, count: count)
        diag("account", "signed out")
    }

    /// `DELETE /v1/me`: the account, its runs, coach memories and public page are deleted on the
    /// server; then the session, caches and web storage go from the phone. Throws when the server
    /// did not confirm, and then nothing local is touched.
    static func deleteAccount(settings: AppSettings) async throws {
        let base = settings.apiBaseURL
        let accountKey = settings.accountKey
        let (_, status) = try await settings.perform { try AuthAPI.deleteAccountRequest(base: base, credentials: $0) }
        try AuthAPI.checkDeleted(status: status)
        // the same Apple ID signed up again is a new runner and gets the first-run guide
        FirstRunRecord.forget(accountKey)
        // and is asked again before AI voice coaching (Guideline 5.1.2(i), COCH-54)
        AIConsentRecord.revoke(accountKey)
        settings.inviteCode = ""
        let count = await settings.auth.clear()
        await endAccount(settings: settings, count: count)
        diag("account", "account deleted")
    }

    /// Waits for the wipe `applySession` starts when the session goes away, the same one a
    /// refused refresh runs. `auth`'s own change notice may have got there first and started it.
    private static func endAccount(settings: AppSettings, count: Int) async {
        if let wipe = settings.applySession(nil, count) ?? settings.accountWipe {
            await wipe.value
        } else {
            await wipeLocalData(settings: settings)
        }
    }

    /// Nothing of the previous account may show up for the next one: the dashboard cache
    /// (`dashboard_cache.json`), the web view's storage and HTTP cache, the running sync ledger
    /// and the coach list.
    static func wipeLocalData(settings: AppSettings) async {
        // the coach leaves with the account, and nothing it could not hear is kept (COCH-54)
        await VoiceSession.shared.stop(discardOfflineSpeech: true)
        // also when the coach was already gone: a transcription still under way gives nothing back
        OfflineVoiceRecorder.shared.discard(releaseEngine: true)
        await DashboardDataStore.shared.wipe()
        await WKWebsiteDataStore.default().removeData(
            ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast
        )
        URLCache.shared.removeAllCachedResponses()
        RunningPageSync.shared.forgetAccount()
        CoachCatalog.shared.refresh(settings, force: true)
        DashboardDataStore.shared.use(settings)
    }
}
