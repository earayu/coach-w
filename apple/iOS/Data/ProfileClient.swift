import CoachKit
import Foundation

/// Runs the profile requests CoachKit builds (`GET / PATCH /v1/me/profile`, spec 11.2).
enum ProfileClient {
    @MainActor
    static func load(_ settings: AppSettings) async throws -> AthleteProfile {
        try await run(ProfileAPI.getRequest(
            base: settings.apiBaseURL, inviteCode: settings.trimmedInviteCode, athleteID: settings.athleteID
        ))
    }

    @MainActor
    static func save(_ changes: ProfileChanges, _ settings: AppSettings) async throws -> AthleteProfile {
        try await run(ProfileAPI.patchRequest(
            changes, base: settings.apiBaseURL, inviteCode: settings.trimmedInviteCode, athleteID: settings.athleteID
        ))
    }

    /// Plain words for any error the calls above throw.
    static func message(for error: Error) -> String {
        (error as? ProfileError)?.message ?? "网络好像不太通，请稍后再试"
    }

    private static func run(_ request: URLRequest) async throws -> AthleteProfile {
        let (data, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        do {
            return try ProfileAPI.decode(status: status, data: data)
        } catch ProfileError.rejected(let detail) {
            // field errors go to diagnostics (they name fields, never values we did not send)
            diag("profile", "server rejected the profile: \(detail.prefix(200))")
            throw ProfileError.rejected(detail)
        }
    }
}
