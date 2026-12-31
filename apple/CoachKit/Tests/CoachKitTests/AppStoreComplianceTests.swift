import Foundation
import Testing

@testable import CoachKit

// Static App Store review gates (COCH-50): the legal links, the Info.plist promises, the app
// icons and the words a release build can show. They read the app's own sources, so a change
// that would get the app rejected fails here first.

/// `apple/`.
private let appleRoot = URL(fileURLWithPath: #filePath)
    .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
    .deletingLastPathComponent()

private func text(_ path: String) throws -> String {
    try String(contentsOf: appleRoot.appending(path: path), encoding: .utf8)
}

// MARK: Links

@Test func legalAndSupportLinksAreOnTheOfficialSite() {
    #expect(LegalLinks.privacyPolicy.absoluteString == "https://coach.apemind.ai/privacy")
    #expect(LegalLinks.termsOfUse.absoluteString == "https://coach.apemind.ai/terms")
    #expect(LegalLinks.support.absoluteString == "https://coach.apemind.ai/support")
    #expect(LegalLinks.all.count == 3)
    for url in LegalLinks.all {
        #expect(url.scheme == "https")
        #expect(url.host == "coach.apemind.ai")
        #expect(url.query == nil && url.fragment == nil)
        #expect(!url.path.isEmpty && url.path != "/")
    }
    #expect(Set(LegalLinks.all).count == LegalLinks.all.count)
}

/// Guideline 3.1.2: the paywall shows the privacy policy and the terms next to 「恢复购买」, and
/// Settings keeps privacy, terms and support together.
@Test func paywallAndSettingsShowEveryLegalLink() throws {
    let paywall = try text("iOS/Billing/ProPaywallView.swift")
    for needle in ["LegalLinks.privacyPolicy", "LegalLinks.termsOfUse", "恢复购买", "隐私政策", "服务条款"] {
        #expect(paywall.contains(needle), "paywall lacks \(needle)")
    }
    let settings = try text("iOS/Settings/SettingsView.swift")
    for needle in ["LegalLinks.privacyPolicy", "LegalLinks.termsOfUse", "LegalLinks.support", "关于与帮助", "帮助与支持"] {
        #expect(settings.contains(needle), "settings lacks \(needle)")
    }
}

/// Guideline 5.1.2(i) (COCH-54): every way the phone can bring the voice coach goes through the
/// consent gate, the sheet links the privacy policy, Settings can revoke, and deleting the
/// account forgets the answer.
@Test func aiVoiceConsentIsWiredEverywhere() throws {
    let voice = try text("iOS/Voice/VoiceSession.swift")
    let content = try text("iOS/ContentView.swift")
    #expect(voice.contains("VoiceAccountBinding.mayStart"), "VoiceSession.start must refuse without consent")
    // every later step rechecks the account that started the session (COCH-54 review)
    for step in ["\"token request\"", "\"token result\"", "\"room connection\"", "\"microphone\"",
                 "\"offline recording\"", "\"microphone retry\""] {
        #expect(voice.contains("stillAllowed(\(step))"), "VoiceSession does not recheck before \(step)")
    }
    #expect(voice.contains("frame.withoutCoordinates().encoded()"), "coach.metrics must not carry lat/lon")
    let app = try text("iOS/CoachWApp.swift")
    #expect(app.contains("watch.canStartWatch") && app.contains("offline.discard(releaseEngine: true)"))
    #expect(content.contains("watch.canStartWatch"))
    let sheet = try text("iOS/Settings/AIConsentSheet.swift")
    for needle in ["LegalLinks.privacyPolicy", "AIConsentCopy.agree", "AIConsentCopy.decline", "ScrollView"] {
        #expect(sheet.contains(needle), "consent sheet lacks \(needle)")
    }
    #expect(content.contains("AIConsentRecord.gate("))
    #expect(occurrences(of: "voice.start(", in: content) == 1, "ContentView must start the voice through the consent gate")
    let settings = try text("iOS/Settings/SettingsView.swift")
    for needle in ["AIConsentCopy.settingsToggle", "AIConsentCopy.settingsSection", "AIConsentRecord.revoke"] {
        #expect(settings.contains(needle), "settings lacks \(needle)")
    }
    let account = try text("iOS/Account/AccountService.swift")
    #expect(account.contains("AIConsentRecord.revoke(accountKey)"), "deleting the account must forget the consent")
    #expect(occurrences(of: "VoiceSession.shared.stop(discardOfflineSpeech: true)", in: account) == 2,
            "sign-out / deletion / binding Apple must stop the voice session")
    #expect(try text("iOS/RootTabView.swift").contains("voice.stop(discardOfflineSpeech: true)"))
    #expect(settings.contains("voice.stop(discardOfflineSpeech: true)"))
}

// MARK: Info.plist

@Test func exportComplianceIsDeclaredForBothApps() throws {
    let project = try text("project.yml")
    #expect(occurrences(of: "ITSAppUsesNonExemptEncryption: false", in: project) == 2)
    #expect(!project.contains("ITSAppUsesNonExemptEncryption: true"))
    for plist in ["iOS/Info.plist", "Watch/Info.plist"] {
        let dict = try plistDictionary(plist)
        #expect(dict["ITSAppUsesNonExemptEncryption"] as? Bool == false, "\(plist)")
    }
}

/// Every permission prompt is plain Chinese for a runner: no template placeholder, no empty or
/// English-only text, no developer words.
@Test func permissionPromptsAreHonestAndFinished() throws {
    let project = try text("project.yml")
    var prompts: [String: String] = [:]
    for line in project.split(separator: "\n") {
        let trimmed = line.trimmingCharacters(in: .whitespaces)
        guard let colon = trimmed.firstIndex(of: ":") else { continue }
        let key = String(trimmed[..<colon])
        guard key.hasSuffix("UsageDescription") else { continue }
        let value = trimmed[trimmed.index(after: colon)...].trimmingCharacters(in: .whitespaces)
        prompts[key + "#\(prompts.count)"] = value.trimmingCharacters(in: CharacterSet(charactersIn: "\""))
    }
    let keys = Set(prompts.keys.map { String($0.split(separator: "#")[0]) })
    let required = [
        "INFOPLIST_KEY_NSHealthShareUsageDescription", "INFOPLIST_KEY_NSHealthUpdateUsageDescription",
        "NSMicrophoneUsageDescription", "NSLocationWhenInUseUsageDescription",
        "NSSpeechRecognitionUsageDescription", "NSPhotoLibraryAddUsageDescription",
    ]
    for key in required { #expect(keys.contains(key), "missing \(key)") }
    for (key, value) in prompts {
        #expect(value.count >= 12, "\(key) is too short")
        #expect(value.unicodeScalars.contains { (0x4E00...0x9FFF).contains($0.value) }, "\(key) is not Chinese")
        let lower = value.lowercased()
        for bad in ["$(", "todo", "lorem", "placeholder", "this app", "needs access", "测试", "内测"] {
            #expect(!lower.contains(bad), "\(key) contains \(bad)")
        }
    }
}

@Test func appIconsAreComplete() throws {
    let phone = try iconImages("iOS/Assets.xcassets/AppIcon.appiconset")
    #expect(phone.contains { $0["size"] as? String == "1024x1024" && $0["appearances"] == nil })
    let watch = try iconImages("Watch/Assets.xcassets/AppIcon.appiconset")
    #expect(watch.contains { $0["size"] as? String == "1024x1024" })
    for (set, images) in [("iOS/Assets.xcassets/AppIcon.appiconset", phone), ("Watch/Assets.xcassets/AppIcon.appiconset", watch)] {
        for image in images {
            let name = try #require(image["filename"] as? String, "\(set) has an empty slot")
            #expect(FileManager.default.fileExists(atPath: appleRoot.appending(path: "\(set)/\(name)").path), "\(name) missing")
        }
    }
    let project = try text("project.yml")
    #expect(occurrences(of: "ASSETCATALOG_COMPILER_APPICON_NAME: AppIcon", in: project) == 2)
}

// MARK: Release copy

/// What a release build shows never names a model vendor or calls itself a test build. Debug-only
/// code (`#if DEBUG`) is left out, comments too; string literals are what reach the screen.
@Test func releaseCopyNamesNoModelAndNoTestBuild() throws {
    let banned = ["qwen", "通义", "千问", "dashscope", "deepseek", "gpt", "openai", "claude", "gemini", "llama",
                  "内测", "测试版", "公测", "体验版", "testflight", "beta"]
    var hits: [String] = []
    for dir in ["iOS", "Watch", "Shared"] {
        for file in try swiftFiles(in: dir) {
            let source = try String(contentsOf: file, encoding: .utf8)
            for literal in stringLiterals(in: releaseOnly(source)) {
                let lower = literal.lowercased()
                for word in banned where contains(word: word, in: lower) {
                    hits.append("\(file.lastPathComponent): \"\(literal)\"")
                }
            }
        }
    }
    for line in [FirstRunCopy.title, FirstRunCopy.headline, FirstRunCopy.detail, FirstRunCopy.connect, FirstRunCopy.skip,
                 FirstRunCopy.skipWhileSyncing, FirstRunCopy.noRunsYet, FirstRunCopy.noRunsYetDetail] {
        for word in banned where contains(word: word, in: line.lowercased()) { hits.append("FirstRunCopy: \(line)") }
    }
    for line in AIConsentCopy.all {
        for word in banned where contains(word: word, in: line.lowercased()) { hits.append("AIConsentCopy: \(line)") }
    }
    #expect(hits.isEmpty, "\(hits)")
}

@Test func releaseOnlyDropsDebugBranches() {
    let source = """
    let a = "keep"
    #if DEBUG
    let b = "Qwen debug"
    #if os(iOS)
    let c = "nested"
    #endif
    #else
    let d = "release"
    #endif
    let e = "tail" // "comment"
    """
    #expect(stringLiterals(in: releaseOnly(source)) == ["keep", "release", "tail"])
}

// MARK: Helpers

private func occurrences(of needle: String, in haystack: String) -> Int {
    haystack.components(separatedBy: needle).count - 1
}

private func plistDictionary(_ path: String) throws -> [String: Any] {
    let data = try Data(contentsOf: appleRoot.appending(path: path))
    return try #require(try PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any])
}

private func iconImages(_ set: String) throws -> [[String: Any]] {
    let data = try Data(contentsOf: appleRoot.appending(path: "\(set)/Contents.json"))
    let root = try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
    return try #require(root["images"] as? [[String: Any]])
}

private func swiftFiles(in dir: String) throws -> [URL] {
    let root = appleRoot.appending(path: dir)
    let walker = try #require(FileManager.default.enumerator(at: root, includingPropertiesForKeys: nil))
    return walker.compactMap { $0 as? URL }.filter { $0.pathExtension == "swift" }
}

/// Latin words match whole words only ("beta", not "alphabet"); Chinese ones anywhere.
private func contains(word: String, in text: String) -> Bool {
    guard word.unicodeScalars.allSatisfy(\.isASCII) else { return text.contains(word) }
    var start = text.startIndex
    while let range = text.range(of: word, range: start..<text.endIndex) {
        let before = range.lowerBound == text.startIndex ? nil : text[text.index(before: range.lowerBound)]
        let after = range.upperBound == text.endIndex ? nil : text[range.upperBound]
        let isWordChar: (Character?) -> Bool = { $0.map { $0.isASCII && ($0.isLetter || $0.isNumber) } ?? false }
        if !isWordChar(before) && !isWordChar(after) { return true }
        start = range.upperBound
    }
    return false
}

/// The source a release build compiles: `#if DEBUG` branches dropped (their `#else` kept), other
/// conditions kept whole, line comments removed.
private func releaseOnly(_ source: String) -> String {
    // one entry per open `#if`: whether this branch is debug-only
    var stack: [(isDebug: Bool, inDebugBranch: Bool)] = []
    var kept: [Substring] = []
    for line in source.split(separator: "\n", omittingEmptySubsequences: false) {
        let directive = line.trimmingCharacters(in: .whitespaces)
        if directive.hasPrefix("#if") {
            let isDebug = directive == "#if DEBUG"
            stack.append((isDebug, isDebug))
            continue
        }
        if directive.hasPrefix("#elseif") || directive == "#else" {
            if let top = stack.popLast() { stack.append((top.isDebug, false)) }
            continue
        }
        if directive.hasPrefix("#endif") {
            _ = stack.popLast()
            continue
        }
        if stack.contains(where: \.inDebugBranch) { continue }
        kept.append(line)
    }
    return kept.map { line in
        // drop `// ...` outside a string literal
        var inString = false
        var previous: Character?
        for index in line.indices {
            let ch = line[index]
            if ch == "\"" && previous != "\\" { inString.toggle() }
            if !inString, ch == "/", previous == "/" {
                return String(line[..<line.index(before: index)])
            }
            previous = ch
        }
        return String(line)
    }.joined(separator: "\n")
}

/// The contents of every `"..."` literal on a line (multi-line and raw literals are rare in the
/// app and hold no copy).
private func stringLiterals(in source: String) -> [String] {
    var result: [String] = []
    for line in source.split(separator: "\n") {
        var current = ""
        var inString = false
        var previous: Character?
        for ch in line {
            if ch == "\"" && previous != "\\" {
                if inString { result.append(current) }
                current = ""
                inString.toggle()
            } else if inString {
                current.append(ch)
            }
            previous = ch
        }
    }
    return result
}
