import Foundation

/// One voice provider as `POST /v1/providers` reports it. Only `id`, `kind` and `configured`
/// matter to the app: the vendor titles stay on the server.
public struct VoiceProviderInfo: Equatable, Sendable {
    public let id: String
    /// `realtime` (speech-to-speech) or `pipeline` (speech → text → speech).
    public let kind: String
    public let configured: Bool

    public init(id: String, kind: String, configured: Bool) {
        self.id = id
        self.kind = kind
        self.configured = configured
    }
}

/// A running coach the athlete can pick, named for what it is like rather than which model runs it.
public struct CoachChoice: Equatable, Identifiable, Sendable {
    /// The provider id sent to `POST /v1/session`; `""` lets the server pick.
    public let id: String
    public let title: String
    public let detail: String

    /// Always offered first: whatever the server recommends.
    public static let recommended = CoachChoice(id: "", title: "推荐教练", detail: "自动选当前最稳定的跑步教练")

    /// The choices for the settings list: the recommended coach, then each provider the server
    /// can actually run (the default one is already "推荐"), numbered in the server's order.
    public static func list(providers: [VoiceProviderInfo], defaultID: String) -> [CoachChoice] {
        var choices = [recommended]
        var number = 1
        for provider in providers where provider.configured && provider.id != defaultID {
            number += 1
            let detail = provider.kind == "pipeline" ? "回答更稳，接话稍慢一点" : "边跑边聊，接话最快"
            choices.append(CoachChoice(id: provider.id, title: "跑步教练 \(number)", detail: detail))
        }
        return choices
    }

    /// The saved choice if the server still offers it, otherwise the recommended coach, so a
    /// provider the server dropped never blocks connecting.
    public static func effectiveID(saved: String, in choices: [CoachChoice]) -> String {
        choices.contains { $0.id == saved } ? saved : ""
    }
}
