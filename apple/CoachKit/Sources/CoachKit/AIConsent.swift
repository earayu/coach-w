import CryptoKit
import Foundation

/// The accounts on this phone that agreed to AI voice coaching (App Store Guideline 5.1.2(i),
/// COCH-54): before the first voice session, the runner is told that their voice and a short
/// training summary go to Coach W's cloud voice and AI providers, and agrees.
///
/// Kept per account, like `FirstRunCompletions`: another account signed in on the same phone is
/// asked again, signing out keeps the answer for when that account comes back, revoking or
/// deleting the account forgets it. Only a SHA-256 hash of each account key is kept: an invite
/// account's key holds its code.
///
/// Pure state: the app keeps `stored` in `UserDefaults` and asks before every voice connection.
public struct AIConsentStore: Equatable, Sendable {
    /// Bumped when what is shared changes in a way the runner must agree to again; part of the
    /// defaults key, so every account is asked again.
    public static let version = 1
    /// Where the list is kept between launches.
    public static let defaultsKey = "ai_voice_consent_v\(version)_accounts"
    /// More accounts than one phone will see; the oldest go first (and are simply asked again).
    public static let limit = 20

    /// Hashes, as stored, newest last.
    public private(set) var stored: [String]

    public init(stored: [String] = []) {
        self.stored = Array(stored.suffix(Self.limit))
    }

    /// Whether this account agreed. Nobody signed in (nil) never has.
    public func isGranted(_ accountKey: String?) -> Bool {
        guard let accountKey, !accountKey.isEmpty else { return false }
        return stored.contains(Self.digest(accountKey))
    }

    /// 「同意并开始陪跑」.
    public mutating func grant(_ accountKey: String) {
        guard !accountKey.isEmpty else { return }
        let digest = Self.digest(accountKey)
        stored.removeAll { $0 == digest }
        stored.append(digest)
        if stored.count > Self.limit { stored.removeFirst(stored.count - Self.limit) }
    }

    /// Revoked in Settings, or the account was deleted: asked again before the next voice session.
    public mutating func revoke(_ accountKey: String) {
        let digest = Self.digest(accountKey)
        stored.removeAll { $0 == digest }
    }

    static func digest(_ accountKey: String) -> String {
        SHA256.hash(data: Data(accountKey.utf8)).map { String(format: "%02x", $0) }.joined()
    }
}

/// What a tap that would bring the voice coach should do (COCH-54).
public enum AIVoiceGate: Equatable, Sendable {
    /// No voice wanted (coach off, or nobody signed in): carry on without asking.
    case proceedWithoutVoice
    /// Agreed before: connect.
    case proceed
    /// Show the consent sheet first; nothing connects and the microphone stays off until
    /// 「同意并开始陪跑」.
    case askConsent

    public static func decide(wantsVoice: Bool, accountKey: String?, consents: AIConsentStore) -> AIVoiceGate {
        guard wantsVoice else { return .proceedWithoutVoice }
        return consents.isGranted(accountKey) ? .proceed : .askConsent
    }
}

/// Binds a voice session to the account that started it (COCH-54 review). Consent was given by
/// one account; a sign-out, account deletion, binding Apple to an invite account or switching
/// accounts must end that session, and no token request, room connection, microphone or offline
/// recording may happen for anyone else afterwards, retries included.
///
/// Pure state: `VoiceSession` asks `allows` before each of those steps and stops when it says no.
public struct VoiceAccountBinding: Equatable, Sendable {
    /// The account the current session was started for; nil when no session is running.
    public private(set) var startedAccountKey: String?

    public init() {}

    /// Whether a new session may start for the account signed in now.
    public static func mayStart(isConfigured: Bool, accountKey: String, consents: AIConsentStore) -> Bool {
        isConfigured && consents.isGranted(accountKey)
    }

    /// A session starts for this account.
    public mutating func begin(accountKey: String) { startedAccountKey = accountKey }

    /// The session is over.
    public mutating func end() { startedAccountKey = nil }

    /// Whether the running session may take its next step (token, room, microphone, offline
    /// recording): the same account is still signed in and still agrees.
    public func allows(isConfigured: Bool, accountKey: String, consents: AIConsentStore) -> Bool {
        guard let startedAccountKey else { return false }
        return isConfigured && accountKey == startedAccountKey && consents.isGranted(startedAccountKey)
    }
}

/// The consent sheet's and Settings' words, kept here so they are checked with the rest of the
/// release copy: no model or vendor name, nothing about test builds.
public enum AIConsentCopy {
    public static let title = "AI 语音陪跑数据说明"
    public static let lead = "开启 AI 语音陪跑前，请了解你的数据会如何被使用。"
    public static let sharedHeading = "会发送什么"
    public static let shared = "开启 AI 语音陪跑时，你的语音对话与必要的训练摘要（如配速、心率、距离）会发送至 Coach W 的云端语音与 AI 服务商，仅用于实时生成教练回应。"
    public static let neverHeading = "不会做什么"
    public static let never = "绝不用于广告、追踪或第三方模型训练。"
    public static let freeHeading = "不开启也没关系"
    public static let free = "不开启 AI 语音，也能免费使用全部跑步数据、轨迹地图与分享海报。随时可以在「设置 › 隐私与数据」里撤回。"
    public static let privacyLink = "查看隐私政策"
    public static let agree = "同意并开始陪跑"
    public static let agreeOnly = "同意"
    public static let decline = "暂不使用"

    /// Settings, 「隐私与数据」.
    public static let settingsSection = "隐私与数据"
    public static let settingsToggle = "AI 语音陪跑授权"
    public static let settingsGranted = "已授权：开启 AI 语音陪跑时，语音对话与必要训练摘要会发送至云端语音与 AI 服务商，仅用于实时生成教练回应。关闭即可撤回。"
    public static let settingsNotGranted = "未授权：开始 AI 语音陪跑前会先征得你的同意。跑步数据、轨迹地图与分享海报不受影响。"
    public static let settingsSignedOut = "登录后可管理 AI 语音陪跑授权。"
    public static let revokeTitle = "撤回 AI 语音陪跑授权？"
    public static let revokeWhileActive = "教练会立即下线，本次跑步记录不受影响。下次开启语音陪跑前会再次询问你。"
    public static let revokeConfirm = "撤回并让教练下线"
    public static let revokeCancel = "取消"

    public static var all: [String] {
        [title, lead, sharedHeading, shared, neverHeading, never, freeHeading, free, privacyLink, agree, agreeOnly,
         decline, settingsSection, settingsToggle, settingsGranted, settingsNotGranted, settingsSignedOut,
         revokeTitle, revokeWhileActive, revokeConfirm, revokeCancel]
    }
}
