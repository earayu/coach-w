import Foundation

/// One voice provider as `POST /v1/providers` reports it. The vendor and model names stay on the
/// server; since COCH-42 the server sends runner-facing coaches (林教练, 雷教练, 小满, 阿风) with a
/// title, a style line and a tagline.
public struct VoiceProviderInfo: Equatable, Sendable {
    public let id: String
    /// `realtime` (speech-to-speech) or `pipeline` (speech → text → speech).
    public let kind: String
    public let configured: Bool
    /// What the server calls it, e.g. 「林教练 · 温和私教」; "" from servers before COCH-42.
    public let title: String
    /// How it coaches, one sentence.
    public let detail: String
    /// A short line in its voice; only coaches (personas) have one, engines never do.
    public let tagline: String
    public let isDefault: Bool

    public init(
        id: String, kind: String, configured: Bool, title: String = "", detail: String = "",
        tagline: String = "", isDefault: Bool = false
    ) {
        self.id = id
        self.kind = kind
        self.configured = configured
        self.title = title
        self.detail = detail
        self.tagline = tagline
        self.isDefault = isDefault
    }

    /// A runner-facing coach (COCH-42), not an engine or a comparison line.
    public var isPersona: Bool { !tagline.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
}

/// A running coach the athlete can pick, named for what it is like rather than which model runs it.
public struct CoachChoice: Equatable, Identifiable, Sendable {
    /// The provider id sent to `POST /v1/session`; `""` lets the server pick.
    public let id: String
    /// e.g. 「林教练 · 温和私教」.
    public let title: String
    public let detail: String
    /// e.g. 「稳稳陪你跑，每一步都算数」; "" for the older named coaches.
    public let tagline: String
    /// The one the server recommends: selected while the runner has not picked.
    public let isDefault: Bool

    public init(id: String, title: String, detail: String, tagline: String = "", isDefault: Bool = false) {
        self.id = id
        self.title = title
        self.detail = detail
        self.tagline = tagline
        self.isDefault = isDefault
    }

    /// The name before the style, e.g. 「林教练」 from 「林教练 · 温和私教」.
    public var name: String {
        for separator in [" · ", "·", " - "] {
            if let range = title.range(of: separator) {
                let head = title[..<range.lowerBound].trimmingCharacters(in: .whitespaces)
                if !head.isEmpty { return head }
            }
        }
        return title
    }

    /// The style after the name, e.g. 「温和私教」; "" when the title has none.
    public var style: String {
        guard name != title, let range = title.range(of: name) else { return "" }
        return title[range.upperBound...]
            .trimmingCharacters(in: CharacterSet(charactersIn: " ·-"))
    }

    /// The home screen's light line, e.g. 「林教练陪跑」.
    public var companionLine: String { "\(name)陪跑" }

    /// Always offered first by servers before COCH-42, and the only coach while offline.
    public static let recommended = CoachChoice(id: "", title: "推荐教练", detail: "自动选当前最稳定的跑步教练", isDefault: true)

    /// Words that mark an engine or a test line, never a coach for runners. Only a coach (a
    /// persona with a tagline) is shown at all; this catches one mislabeled on the server. No
    /// vendor names here: the app binary carries none.
    static let hiddenWords = ["内测", "实验", "对比", "测试", "开发", "调试", "模型", "引擎", "线路", "Realtime", "LLM", "API", "beta"]

    static func isPresentable(_ text: String) -> Bool {
        !hiddenWords.contains { text.localizedCaseInsensitiveContains($0) }
    }

    /// The choices for the coach picker.
    ///
    /// A server with coaches (COCH-42) is shown as it names them: every configured coach in the
    /// server's order, the recommended one marked default, nothing experimental. An older server
    /// keeps the earlier picker: 「推荐教练」 first, then each other provider it can run, named
    /// 深度教练 (speech → text → speech) or 极速教练 (speech-to-speech), numbered when repeated.
    public static func list(providers: [VoiceProviderInfo], defaultID: String) -> [CoachChoice] {
        let personas = providers.filter {
            $0.isPersona && $0.configured && isPresentable($0.title) && isPresentable($0.detail)
                && isPresentable($0.tagline) && !$0.title.isEmpty
        }
        if !personas.isEmpty {
            let defaultPersona = personas.first { $0.id == defaultID }?.id
                ?? personas.first { $0.isDefault }?.id
                ?? personas[0].id
            return personas.map {
                CoachChoice(id: $0.id, title: $0.title, detail: $0.detail, tagline: $0.tagline, isDefault: $0.id == defaultPersona)
            }
        }
        // the server named coaches but none can run right now: only the recommended one
        if providers.contains(where: \.isPersona) { return [recommended] }

        var choices = [recommended]
        var seen: [String: Int] = [:]
        for provider in providers where provider.configured && provider.id != defaultID {
            let deep = provider.kind == "pipeline"
            let base = deep ? "深度教练" : "极速教练"
            let count = (seen[base] ?? 0) + 1
            seen[base] = count
            let detail = deep ? "想得更深，回答更稳，接话稍慢一点" : "边跑边聊，接话最快"
            choices.append(CoachChoice(id: provider.id, title: count == 1 ? base : "\(base) \(count)", detail: detail))
        }
        return choices
    }

    /// The coach the next session gets: the saved one if offered, else the default one.
    public static func selected(saved: String, in choices: [CoachChoice]) -> CoachChoice {
        choices.first { $0.id == saved }
            ?? choices.first(where: \.isDefault)
            ?? choices.first
            ?? recommended
    }

    /// The title to show for the saved choice; the default coach when it is not offered.
    public static func title(for saved: String, in choices: [CoachChoice]) -> String {
        selected(saved: saved, in: choices).title
    }

    /// The saved choice if the server still offers it, otherwise `""` (the server's default), so
    /// a coach the server dropped never blocks connecting.
    public static func effectiveID(saved: String, in choices: [CoachChoice]) -> String {
        choices.contains { $0.id == saved } ? saved : ""
    }
}
