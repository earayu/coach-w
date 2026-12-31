import Foundation
import Testing

@testable import CoachKit

// App Store Guideline 5.1.2(i) (COCH-54): AI voice coaching only after this account agreed.

private let alice = "https://coach.apemind.ai|account:alice"
private let bob = "https://coach.apemind.ai|account:bob"

@Test func consentIsNotGrantedByDefault() {
    let store = AIConsentStore()
    #expect(!store.isGranted(alice))
    #expect(!store.isGranted(nil))
    #expect(!store.isGranted(""))
    #expect(AIVoiceGate.decide(wantsVoice: true, accountKey: alice, consents: store) == .askConsent)
}

@Test func grantedConsentSurvivesARelaunch() {
    var store = AIConsentStore()
    store.grant(alice)
    #expect(store.isGranted(alice))
    // what UserDefaults hands back next launch
    let reloaded = AIConsentStore(stored: store.stored)
    #expect(reloaded.isGranted(alice))
    #expect(reloaded == store)
    #expect(AIVoiceGate.decide(wantsVoice: true, accountKey: alice, consents: reloaded) == .proceed)
}

@Test func consentIsKeptPerAccount() {
    var store = AIConsentStore()
    store.grant(alice)
    #expect(!store.isGranted(bob))
    // the same account on another site, or the invite-code account on this phone, is another runner
    #expect(!store.isGranted("http://192.168.1.2:8000|account:alice"))
    #expect(!store.isGranted("https://coach.apemind.ai|invite:"))
    store.grant(bob)
    store.revoke(alice)
    #expect(!store.isGranted(alice))
    #expect(store.isGranted(bob))
}

@Test func revokedConsentAsksAgain() {
    var store = AIConsentStore()
    store.grant(alice)
    store.revoke(alice)
    #expect(!store.isGranted(alice))
    #expect(AIVoiceGate.decide(wantsVoice: true, accountKey: alice, consents: store) == .askConsent)
    store.grant(alice)
    #expect(store.isGranted(alice))
    #expect(store.stored.count == 1)
}

@Test func deletingTheAccountLeavesNothingBehind() {
    var store = AIConsentStore()
    store.grant(alice)
    store.grant(alice)
    store.grant(bob)
    store.revoke(alice)
    #expect(!store.stored.contains(AIConsentStore.digest(alice)))
    #expect(AIConsentStore(stored: store.stored).isGranted(alice) == false)
    store.revoke(bob)
    #expect(store.stored.isEmpty)
}

@Test func onlyHashesAreStored() {
    var store = AIConsentStore()
    let invite = "https://coach.apemind.ai|invite:secret-code"
    store.grant(invite)
    #expect(store.stored.count == 1)
    #expect(!store.stored[0].contains("secret"))
    #expect(store.stored[0].count == 64)
    #expect(AIConsentStore.defaultsKey == "ai_voice_consent_v1_accounts")
}

@Test func theListStaysSmall() {
    var store = AIConsentStore()
    for i in 0..<(AIConsentStore.limit + 5) { store.grant("k\(i)") }
    #expect(store.stored.count == AIConsentStore.limit)
    #expect(store.isGranted("k\(AIConsentStore.limit + 4)"))
    #expect(!store.isGranted("k0"))
}

@Test func noVoiceWantedNeverAsks() {
    #expect(AIVoiceGate.decide(wantsVoice: false, accountKey: alice, consents: AIConsentStore()) == .proceedWithoutVoice)
    #expect(AIVoiceGate.decide(wantsVoice: false, accountKey: nil, consents: AIConsentStore()) == .proceedWithoutVoice)
}

@Test func consentCopyIsHonestAndComplete() {
    #expect(AIConsentCopy.title == "AI 语音陪跑数据说明")
    #expect(AIConsentCopy.agree == "同意并开始陪跑")
    #expect(AIConsentCopy.decline == "暂不使用")
    #expect(AIConsentCopy.privacyLink == "查看隐私政策")
    for needle in ["语音对话", "配速", "心率", "距离", "云端语音与 AI 服务商", "仅用于实时生成教练回应"] {
        #expect(AIConsentCopy.shared.contains(needle), "missing \(needle)")
    }
    for needle in ["广告", "追踪", "第三方模型训练"] { #expect(AIConsentCopy.never.contains(needle)) }
    for needle in ["免费", "跑步数据", "轨迹地图", "分享海报"] { #expect(AIConsentCopy.free.contains(needle)) }
    #expect(AIConsentCopy.all.allSatisfy { !$0.isEmpty })
}
