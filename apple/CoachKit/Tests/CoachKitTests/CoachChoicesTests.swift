import Testing

@testable import CoachKit

private let providers = [
    VoiceProviderInfo(id: "qwen", kind: "realtime", configured: true),
    VoiceProviderInfo(id: "openrouter", kind: "pipeline", configured: true),
    VoiceProviderInfo(id: "openai", kind: "realtime", configured: false),
    VoiceProviderInfo(id: "gemini", kind: "realtime", configured: true),
]

@Test func listsRecommendedThenConfiguredOthers() {
    let choices = CoachChoice.list(providers: providers, defaultID: "qwen")
    #expect(choices.map(\.id) == ["", "openrouter", "gemini"])
    #expect(choices.map(\.title) == ["推荐教练", "跑步教练 2", "跑步教练 3"])
    #expect(choices[1].detail.contains("稳"))
    #expect(choices[2].detail.contains("快"))
}

@Test func choicesNeverNameModels() {
    let choices = CoachChoice.list(providers: providers, defaultID: "")
    for choice in choices {
        for word in ["Qwen", "OpenRouter", "OpenAI", "Gemini", "Grok", "xAI", "Realtime", "模型", "Key"] {
            #expect(!choice.title.contains(word))
            #expect(!choice.detail.contains(word))
        }
    }
}

@Test func offlineCatalogStillOffersRecommended() {
    #expect(CoachChoice.list(providers: [], defaultID: "") == [.recommended])
}

@Test func droppedProviderFallsBackToRecommended() {
    let choices = CoachChoice.list(providers: providers, defaultID: "qwen")
    #expect(CoachChoice.effectiveID(saved: "gemini", in: choices) == "gemini")
    #expect(CoachChoice.effectiveID(saved: "openai", in: choices) == "")
    #expect(CoachChoice.effectiveID(saved: "qwen", in: choices) == "")
    #expect(CoachChoice.effectiveID(saved: "", in: choices) == "")
}
