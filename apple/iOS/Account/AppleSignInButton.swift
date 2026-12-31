import AuthenticationServices
import CoachKit
import SwiftUI

/// Apple's own 「通过 Apple 登录」 button, wired to `AccountService.signIn` (COCH-41).
///
/// Each tap makes a fresh random nonce: its SHA-256 goes into Apple's request and the raw value
/// to our server with the identity token, so a token cannot be replayed into another sign-in.
/// Only the name is asked for (Apple gives it on the first authorization only); no e-mail. A
/// seed athlete's invite code goes along by itself (`AccountService`), so the same button both
/// signs new runners up and keeps an existing athlete's runs.
struct AppleSignInButton: View {
    let settings: AppSettings
    var label: SignInWithAppleButton.Label = .signIn
    /// Busy while the server checks the sign-in.
    @Binding var isWorking: Bool
    /// A failure in plain words; nil clears it (also when the person cancelled).
    let onError: (String?) -> Void
    var onSignedIn: (AuthTokenResponse) -> Void = { _ in }

    @State private var rawNonce = ""

    var body: some View {
        SignInWithAppleButton(label) { request in
            onError(nil)
            rawNonce = AuthNonce.random()
            request.requestedScopes = [.fullName]
            request.nonce = AuthNonce.sha256(rawNonce)
        } onCompletion: { result in
            handle(result)
        }
        .signInWithAppleButtonStyle(.white)
        .frame(height: 52)
        .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
        .disabled(isWorking)
        .opacity(isWorking ? 0.6 : 1)
        .overlay {
            if isWorking { ProgressView().tint(.black) }
        }
        .accessibilityHint("用你的 Apple 账号登录")
    }

    private func handle(_ result: Result<ASAuthorization, Error>) {
        switch result {
        case .failure(let error):
            if let auth = error as? ASAuthorizationError, auth.code == .canceled {
                diag("account", "apple sign-in cancelled")
                return
            }
            diag("account", "apple sign-in failed: \((error as NSError).domain) \((error as NSError).code)")
            onError("Apple 登录没有完成，请再试一次")
        case .success(let authorization):
            guard let credential = authorization.credential as? ASAuthorizationAppleIDCredential,
                  let tokenData = credential.identityToken,
                  let token = String(data: tokenData, encoding: .utf8), !rawNonce.isEmpty
            else {
                onError("Apple 登录没有完成，请再试一次")
                return
            }
            let nonce = rawNonce
            rawNonce = ""
            isWorking = true
            Task {
                defer { isWorking = false }
                do {
                    let response = try await AccountService.signIn(
                        identityToken: token, rawNonce: nonce, fullName: credential.fullName, settings: settings
                    )
                    onSignedIn(response)
                } catch let error as AuthError {
                    onError(error.message)
                } catch {
                    onError("网络好像不太通，连上后再试")
                }
            }
        }
    }
}
