import CoachKit
import Foundation

/// What the token API hands out for one coach session (server/src/coachw/api/app.py).
struct SessionGrant: Decodable, Sendable {
    let serverUrl: String
    let room: String
    let token: String
    let maxSessionS: Int
}

/// One voice provider reported by `POST /v1/providers`.
struct ServerProvider: Decodable, Sendable, Identifiable, Equatable {
    let id: String
    let title: String?
    let detail: String?
    let kind: String
    let configured: Bool
    /// Only runner-facing coaches have one (COCH-42).
    let tagline: String?
    let isDefault: Bool?
}

/// Available voice providers and server default from `POST /v1/providers`.
struct ProviderCatalog: Decodable, Sendable, Equatable {
    let defaultProvider: String
    let providers: [ServerProvider]

    /// The coaches to offer, named by CoachKit so no vendor or model name reaches the screen.
    var coachChoices: [CoachChoice] {
        CoachChoice.list(
            providers: providers.map {
                VoiceProviderInfo(
                    id: $0.id, kind: $0.kind, configured: $0.configured, title: $0.title ?? "",
                    detail: $0.detail ?? "", tagline: $0.tagline ?? "", isDefault: $0.isDefault ?? false
                )
            },
            defaultID: defaultProvider
        )
    }
}

private struct ErrorBody: Decodable {
    let detail: String?
}

enum TokenError: LocalizedError {
    case invalidBaseURL
    case unknownInvite
    /// 429 "daily voice minutes used up": the only refusal that offers Pro.
    case quotaExhausted
    /// 429 from the request rate limit: wait a moment, no paywall.
    case rateLimited
    case providerUnavailable(String)
    case server(Int)

    var errorDescription: String? {
        switch self {
        case .invalidBaseURL: "服务地址不对"
        case .unknownInvite: "登录已过期，请到设置里重新登录"
        case .quotaExhausted: "今天的语音陪跑时长用完了，手表照常记录"
        case .rateLimited: "操作太快了，稍后再试"
        case .providerUnavailable: "这位教练暂时不在，换一位教练试试"
        case .server: "服务暂时不可用，请稍后再试"
        }
    }
}

enum TokenClient {
    /// `POST /v1/session`. Bearer when signed in (the body then carries no invite code), the
    /// invite code and athlete id otherwise; a 401 with a session refreshes the token once.
    @MainActor
    static func requestSession(
        settings: AppSettings,
        cueWriter: String = "",
        voiceProvider: String = ""
    ) async throws -> SessionGrant {
        // http / https only: anything else would send credentials somewhere unexpected
        guard let base = ServerAddress.parse(settings.apiBaseURL) else { throw TokenError.invalidBaseURL }
        let (data, status) = try await settings.perform { credentials in
            var request = URLRequest(url: base.appending(path: "v1/session"), timeoutInterval: 15)
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            credentials.apply(to: &request)
            request.httpBody = try JSONEncoder().encode([
                "invite_code": credentials.bodyInviteCode,
                "athlete_id": credentials.bodyAthleteID,
                "cue_writer": cueWriter,
                "voice_provider": voiceProvider,
            ])
            return request
        }
        switch status {
        case 200:
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            return try decoder.decode(SessionGrant.self, from: data)
        case 400:
            let detail = (try? JSONDecoder().decode(ErrorBody.self, from: data).detail) ?? "provider not configured"
            diag("voice", "session refused: \(detail)")
            throw TokenError.providerUnavailable(detail)
        case 401: throw TokenError.unknownInvite
        case 429:
            switch SessionTooManyRequests.classify(body: data) {
            case .dailyMinutesUsedUp: throw TokenError.quotaExhausted
            case .rateLimited:
                diag("voice", "session rate limited")
                throw TokenError.rateLimited
            }
        default: throw TokenError.server(status)
        }
    }

    @MainActor
    static func fetchProviders(settings: AppSettings) async throws -> ProviderCatalog {
        guard let base = ServerAddress.parse(settings.apiBaseURL) else { throw TokenError.invalidBaseURL }
        let (data, status) = try await settings.perform { credentials in
            var request = URLRequest(url: base.appending(path: "v1/providers"), timeoutInterval: 10)
            request.httpMethod = "POST"
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            credentials.apply(to: &request)
            request.httpBody = try JSONEncoder().encode(["invite_code": credentials.bodyInviteCode])
            return request
        }
        switch status {
        case 200:
            let decoder = JSONDecoder()
            decoder.keyDecodingStrategy = .convertFromSnakeCase
            return try decoder.decode(ProviderCatalog.self, from: data)
        case 401: throw TokenError.unknownInvite
        default: throw TokenError.server(status)
        }
    }
}
