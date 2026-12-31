import CoachKit
import SwiftUI

/// Which accounts on this phone agreed to AI voice coaching (COCH-54), in `UserDefaults`.
@MainActor
enum AIConsentRecord {
    static func isGranted(_ accountKey: String) -> Bool { load().isGranted(accountKey) }

    static func grant(_ accountKey: String) {
        var record = load()
        record.grant(accountKey)
        save(record)
        diag("consent", "ai voice consent granted")
    }

    /// Revoked in Settings, or the account was deleted.
    static func revoke(_ accountKey: String) {
        var record = load()
        record.revoke(accountKey)
        save(record)
        diag("consent", "ai voice consent revoked")
    }

    /// Every account's answer, for checks that compare accounts (`VoiceAccountBinding`).
    static func store() -> AIConsentStore { load() }

    static func gate(wantsVoice: Bool, settings: AppSettings) -> AIVoiceGate {
        AIVoiceGate.decide(
            wantsVoice: wantsVoice,
            accountKey: settings.isConfigured ? settings.accountKey : nil,
            consents: load()
        )
    }

    private static func load() -> AIConsentStore {
        AIConsentStore(stored: UserDefaults.standard.stringArray(forKey: AIConsentStore.defaultsKey) ?? [])
    }

    private static func save(_ record: AIConsentStore) {
        UserDefaults.standard.set(record.stored, forKey: AIConsentStore.defaultsKey)
    }
}

/// App Store Guideline 5.1.2(i) (COCH-54): shown before the first AI voice session of an account.
/// Nothing connects and the microphone stays off while it is up. The words scroll at any text
/// size while the two buttons stay pinned at the bottom.
struct AIConsentSheet: View {
    /// 「同意并开始陪跑」 from a run or a chat; plain 「同意」 from Settings.
    var agreeTitle: String = AIConsentCopy.agree
    let onAgree: () -> Void
    let onDecline: () -> Void

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 22) {
                    Image(systemName: "waveform.badge.mic")
                        .font(.system(size: 40, weight: .semibold))
                        .foregroundStyle(Theme.accent)
                        .accessibilityHidden(true)
                    VStack(alignment: .leading, spacing: 10) {
                        Text(AIConsentCopy.title)
                            .font(.title2.weight(.bold))
                            .foregroundStyle(.white)
                            .accessibilityAddTraits(.isHeader)
                        Text(AIConsentCopy.lead)
                            .font(.subheadline)
                            .foregroundStyle(Theme.secondaryText)
                    }
                    point("arrow.up.circle", AIConsentCopy.sharedHeading, AIConsentCopy.shared)
                    point("hand.raised", AIConsentCopy.neverHeading, AIConsentCopy.never)
                    point("chart.bar.xaxis", AIConsentCopy.freeHeading, AIConsentCopy.free)
                    Link(destination: LegalLinks.privacyPolicy) {
                        Label(AIConsentCopy.privacyLink, systemImage: "doc.text.magnifyingglass")
                            .font(.subheadline.weight(.semibold))
                    }
                    .foregroundStyle(Theme.accent)
                }
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 24)
                .padding(.top, 28)
                .padding(.bottom, 16)
            }
            .scrollBounceBehavior(.basedOnSize)

            VStack(spacing: 10) {
                Button {
                    diag("phone-ui", "ai voice consent agreed")
                    onAgree()
                } label: {
                    Text(agreeTitle)
                        .font(.headline)
                        .foregroundStyle(.black)
                        .multilineTextAlignment(.center)
                        .padding(.vertical, 12)
                        .frame(maxWidth: .infinity, minHeight: 52)
                        .background(Theme.accent, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                }
                .buttonStyle(.plain)
                Button {
                    diag("phone-ui", "ai voice consent declined")
                    onDecline()
                } label: {
                    Text(AIConsentCopy.decline)
                        .font(.body.weight(.semibold))
                        .foregroundStyle(Theme.secondaryText)
                        .frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(.plain)
            }
            // still large, but never so large the two buttons push each other off screen
            .dynamicTypeSize(...DynamicTypeSize.accessibility2)
            .padding(.horizontal, 24)
            .padding(.top, 12)
            .padding(.bottom, 12)
            .background(Theme.canvas)
        }
        .background(Theme.canvas.ignoresSafeArea())
        .presentationDetents([.large])
        .presentationDragIndicator(.visible)
        .presentationBackground(Theme.canvas)
        .tint(Theme.accent)
        .preferredColorScheme(.dark)
    }

    private func point(_ symbol: String, _ heading: String, _ detail: String) -> some View {
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: symbol)
                .font(.title3)
                .foregroundStyle(Theme.accent)
                .frame(width: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 4) {
                Text(heading)
                    .font(.headline)
                    .foregroundStyle(.white)
                Text(detail)
                    .font(.subheadline)
                    .foregroundStyle(Theme.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .accessibilityElement(children: .combine)
    }
}
