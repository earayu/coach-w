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
    #expect(choices.map(\.title) == ["推荐教练", "深度教练", "极速教练"])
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

@Test func sameStyleCoachesAreNumbered() {
    let more = providers + [VoiceProviderInfo(id: "grok", kind: "realtime", configured: true)]
    let choices = CoachChoice.list(providers: more, defaultID: "qwen")
    #expect(choices.map(\.title) == ["推荐教练", "深度教练", "极速教练", "极速教练 2"])
}

@Test func titleFollowsTheSavedChoice() {
    let choices = CoachChoice.list(providers: providers, defaultID: "qwen")
    #expect(CoachChoice.title(for: "openrouter", in: choices) == "深度教练")
    #expect(CoachChoice.title(for: "", in: choices) == "推荐教练")
    // a coach the server dropped reads as the recommended one it falls back to
    #expect(CoachChoice.title(for: "openai", in: choices) == "推荐教练")
}

// MARK: Coaches (COCH-42 server, COCH-46 cards)

/// What `/v1/providers` sends since COCH-42: four coaches, experimental entries hidden unless
/// asked for (and shown here as a server that leaks one, to prove the cards drop it).
private let coachCatalog = [
    VoiceProviderInfo(id: "warm", kind: "pipeline", configured: true, title: "林教练 · 温和私教",
                      detail: "沉稳温和、懂鼓励，结合你最近的跑量和心率，给具体又不焦虑的建议",
                      tagline: "稳稳陪你跑，每一步都算数", isDefault: true),
    VoiceProviderInfo(id: "strict", kind: "pipeline", configured: true, title: "雷教练 · 硬核备赛",
                      detail: "盯配速、盯心率区间，直给间歇和阈值训练建议，干脆利落", tagline: "目标就在前面，别松劲"),
    VoiceProviderInfo(id: "buddy", kind: "realtime", configured: true, title: "小满 · 轻松跑友",
                      detail: "像身边一起夜跑的搭子，随时插话、随时打断", tagline: "边跑边聊，不知不觉就到终点"),
    VoiceProviderInfo(id: "pacer", kind: "realtime", configured: false, title: "阿风 · 极速配速员",
                      detail: "开口最快、短促利落", tagline: "稳住节奏，呼吸跟上"),
    VoiceProviderInfo(id: "v2_pipeline_sol", kind: "pipeline", configured: true, title: "深度教练",
                      detail: "想得更深、建议更具体（内测）"),
    VoiceProviderInfo(id: "lab", kind: "realtime", configured: true, title: "实验线路 A",
                      detail: "开发对比用", tagline: "x"),
]

@Test func coachCardsShowConfiguredPersonasInServerOrder() {
    let choices = CoachChoice.list(providers: coachCatalog, defaultID: "warm")
    #expect(choices.map(\.id) == ["warm", "strict", "buddy"])
    #expect(choices.map(\.name) == ["林教练", "雷教练", "小满"])
    #expect(choices.map(\.style) == ["温和私教", "硬核备赛", "轻松跑友"])
    #expect(choices[0].tagline == "稳稳陪你跑，每一步都算数")
    #expect(choices[0].companionLine == "林教练陪跑")
}

@Test func coachCardsNeverShowEnginesTestLinesOrModels() {
    let choices = CoachChoice.list(providers: coachCatalog, defaultID: "warm")
    for choice in choices {
        for word in ["内测", "实验", "对比", "Qwen", "OpenAI", "Gemini", "模型", "Realtime"] {
            #expect(!choice.title.contains(word))
            #expect(!choice.detail.contains(word))
            #expect(!choice.tagline.contains(word))
        }
    }
    #expect(!choices.contains { $0.id == "v2_pipeline_sol" || $0.id == "lab" || $0.id == "" })
}

@Test func defaultCoachIsSelectedUntilTheRunnerPicks() {
    let choices = CoachChoice.list(providers: coachCatalog, defaultID: "warm")
    #expect(choices.filter(\.isDefault).map(\.id) == ["warm"])
    #expect(CoachChoice.selected(saved: "", in: choices).id == "warm")
    #expect(CoachChoice.selected(saved: "strict", in: choices).id == "strict")
    #expect(CoachChoice.title(for: "buddy", in: choices) == "小满 · 轻松跑友")
    // a coach that went away (or an engine id an older build saved) reads as the default one
    #expect(CoachChoice.selected(saved: "pacer", in: choices).id == "warm")
    #expect(CoachChoice.selected(saved: "qwen", in: choices).id == "warm")
    #expect(CoachChoice.effectiveID(saved: "qwen", in: choices) == "")
    #expect(CoachChoice.effectiveID(saved: "strict", in: choices) == "strict")
}

@Test func defaultFollowsServerDefaultIDThenFlagThenFirst() {
    #expect(CoachChoice.list(providers: coachCatalog, defaultID: "buddy").filter(\.isDefault).map(\.id) == ["buddy"])
    // the server's default is an engine the cards do not show: its flagged coach
    #expect(CoachChoice.list(providers: coachCatalog, defaultID: "v2_pipeline_sol").filter(\.isDefault).map(\.id) == ["warm"])
    let unflagged = coachCatalog.dropFirst().map { $0 }
    #expect(CoachChoice.list(providers: unflagged, defaultID: "").filter(\.isDefault).map(\.id) == ["strict"])
}

@Test func noRunnableCoachFallsBackToRecommended() {
    let offline = coachCatalog.map {
        VoiceProviderInfo(id: $0.id, kind: $0.kind, configured: false, title: $0.title, detail: $0.detail, tagline: $0.tagline)
    }
    #expect(CoachChoice.list(providers: offline, defaultID: "warm") == [.recommended])
}

@Test func nameWithoutStyleIsTheTitle() {
    let plain = CoachChoice(id: "x", title: "推荐教练", detail: "")
    #expect(plain.name == "推荐教练")
    #expect(plain.style == "")
    #expect(plain.companionLine == "推荐教练陪跑")
}
