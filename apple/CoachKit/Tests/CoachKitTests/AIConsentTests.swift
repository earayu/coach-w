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

// MARK: A voice session belongs to the account that started it (COCH-54 review)

private func granted(_ keys: String...) -> AIConsentStore {
    var store = AIConsentStore()
    for key in keys { store.grant(key) }
    return store
}

@Test func voiceStartsOnlyForAConfiguredAccountThatAgreed() {
    #expect(VoiceAccountBinding.mayStart(isConfigured: true, accountKey: alice, consents: granted(alice)))
    #expect(!VoiceAccountBinding.mayStart(isConfigured: true, accountKey: bob, consents: granted(alice)))
    #expect(!VoiceAccountBinding.mayStart(isConfigured: false, accountKey: alice, consents: granted(alice)))
}

@Test func noSessionAllowsNothing() {
    #expect(!VoiceAccountBinding().allows(isConfigured: true, accountKey: alice, consents: granted(alice)))
}

@Test func theSameAccountKeepsItsSession() {
    var binding = VoiceAccountBinding()
    binding.begin(accountKey: alice)
    #expect(binding.startedAccountKey == alice)
    #expect(binding.allows(isConfigured: true, accountKey: alice, consents: granted(alice)))
}

@Test func switchingAccountsRefusesTheRetry() {
    var binding = VoiceAccountBinding()
    binding.begin(accountKey: alice)
    // another account signed in meanwhile, even one that agreed itself
    #expect(!binding.allows(isConfigured: true, accountKey: bob, consents: granted(alice, bob)))
    // an invite account bound to Apple is another key
    var invite = VoiceAccountBinding()
    let inviteKey = "https://coach.apemind.ai|invite:code"
    invite.begin(accountKey: inviteKey)
    #expect(!invite.allows(isConfigured: true, accountKey: alice, consents: granted(inviteKey, alice)))
}

@Test func signingOutRefusesTheRetry() {
    var binding = VoiceAccountBinding()
    binding.begin(accountKey: alice)
    #expect(!binding.allows(isConfigured: false, accountKey: "https://coach.apemind.ai|invite:", consents: granted(alice)))
}

@Test func deletingTheAccountOrRevokingRefusesTheRetry() {
    var binding = VoiceAccountBinding()
    binding.begin(accountKey: alice)
    var consents = granted(alice)
    consents.revoke(alice)  // what deleteAccount and Settings do
    #expect(!binding.allows(isConfigured: true, accountKey: alice, consents: consents))
}

@Test func anEndedSessionAllowsNothing() {
    var binding = VoiceAccountBinding()
    binding.begin(accountKey: alice)
    binding.end()
    #expect(binding.startedAccountKey == nil)
    #expect(!binding.allows(isConfigured: true, accountKey: alice, consents: granted(alice)))
}

// MARK: No exact position goes to the voice coach (COCH-54 review)

@Test func voiceFramesCarryNoCoordinates() throws {
    let frame = MetricsFrame(
        seq: 7, ts: 1_700_000_000_000, activity: "running", state: .running, elapsedS: 600,
        hrBpm: 152, distanceM: 2100, speedMps: 3.2, lat: 31.2304, lon: 121.4737, altM: 42
    )
    let stripped = frame.withoutCoordinates()
    #expect(stripped.lat == nil && stripped.lon == nil)
    #expect(stripped.altM == 42 && stripped.hrBpm == 152 && stripped.distanceM == 2100 && stripped.speedMps == 3.2)
    let json = try #require(String(data: stripped.encoded(), encoding: .utf8))
    #expect(!json.contains("\"lat\"") && !json.contains("\"lon\""))
    for key in ["\"alt_m\"", "\"hr_bpm\"", "\"distance_m\"", "\"speed_mps\""] { #expect(json.contains(key), "missing \(key)") }
    // the phone's own copy keeps the fix
    #expect(frame.lat == 31.2304 && frame.lon == 121.4737)
}
