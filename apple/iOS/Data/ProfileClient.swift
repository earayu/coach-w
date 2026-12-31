import CoachKit
import Foundation

/// Runs the profile requests CoachKit builds (`GET / PATCH /v1/me/profile`, spec 11.2).
enum ProfileClient {
    @MainActor
    static func load(_ settings: AppSettings) async throws -> AthleteProfile {
        let base = settings.apiBaseURL
        return try await run(settings) { try ProfileAPI.getRequest(base: base, credentials: $0) }
    }

    @MainActor
    static func save(_ changes: ProfileChanges, _ settings: AppSettings) async throws -> AthleteProfile {
        let base = settings.apiBaseURL
        return try await run(settings) { try ProfileAPI.patchRequest(changes, base: base, credentials: $0) }
    }

    /// Plain words for any error the calls above throw.
    static func message(for error: Error) -> String {
        (error as? ProfileError)?.message ?? "网络好像不太通，请稍后再试"
    }

    /// Bearer when signed in (a 401 refreshes once), the invite headers otherwise.
    @MainActor
    private static func run(
        _ settings: AppSettings, _ build: @escaping @Sendable (AuthCredentials) throws -> URLRequest
    ) async throws -> AthleteProfile {
        let (data, status) = try await settings.perform(build)
        do {
            return try ProfileAPI.decode(status: status, data: data)
        } catch ProfileError.rejected(let detail) {
            // field errors go to diagnostics (they name fields, never values we did not send)
            diag("profile", "server rejected the profile: \(detail.prefix(200))")
            throw ProfileError.rejected(detail)
        }
    }
}
