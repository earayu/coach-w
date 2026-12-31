import Foundation
import Testing

@testable import CoachKit

private let origin = URL(string: "https://coach.apemind.ai")!
private let pngHeader: [UInt8] = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]

@Test func authScriptSetsBothFieldsForTheOrigin() {
    let script = DashboardBridge.authScript(inviteCode: " code-1 \n", athleteID: "a-1", origin: origin)
    #expect(script.contains(#"window.location.origin !== "https:\/\/coach.apemind.ai""#))
    #expect(script.contains("__COACHW_AUTH__"))
    #expect(script.contains(#"inviteCode: "code-1""#))
    #expect(script.contains(#"athleteId: "a-1""#))
}

@Test func authScriptOriginDropsPathAndKeepsPort() {
    let script = DashboardBridge.authScript(
        inviteCode: "c", athleteID: "a", origin: URL(string: "http://192.168.1.10:8000/app/dashboard?x=1")!
    )
    #expect(script.contains(#""http:\/\/192.168.1.10:8000""#))
    #expect(!script.contains("dashboard"))
}

@Test func authScriptCannotBeBrokenOutOf() {
    let hostile = "\"; alert(1); //</script><script>x\u{2028}y\u{2029}&'\\"
    let script = DashboardBridge.authScript(inviteCode: hostile, athleteID: hostile, origin: origin)
    #expect(!script.contains("</script>"))
    #expect(!script.contains("<script>"))
    #expect(!script.contains("\u{2028}"))
    #expect(!script.contains("\u{2029}"))
    // the quote only appears escaped, so it cannot close the string literal
    #expect(script.contains(#"inviteCode: "\"; alert(1);"#))
    #expect(!script.contains("&"))
}

@Test func literalRoundTripsThroughJSON() throws {
    for value in ["plain", "引号\"和\\反斜杠", "</script>", "a\u{2028}b", "a&b<c>d", "\n\t", ""] {
        let literal = DashboardBridge.jsStringLiteral(value)
        #expect(literal.hasPrefix("\"") && literal.hasSuffix("\""))
        let decoded = try JSONSerialization.jsonObject(with: Data(literal.utf8), options: [.fragmentsAllowed]) as? String
        #expect(decoded == value)
    }
}

@Test func shareFallbackUsesTheHandlerName() {
    #expect(DashboardBridge.shareFallbackScript.contains("messageHandlers.coachwShare"))
    #expect(DashboardBridge.shareHandlerName == "coachwShare")
}

@Test func shareFallbackNeverSharesThePageItself() {
    let script = DashboardBridge.shareFallbackScript
    // no fallback to the dashboard's own (personal) address
    #expect(!script.contains("location.href"))
    // files, or no url, are refused so the page uses the PNG channel or a download
    #expect(script.contains("data.files"))
    #expect(script.contains(#"Promise.reject(new TypeError("unsupported share payload"))"#))
    #expect(script.contains(#"postMessage({ type: "url", url: String(data.url) })"#))
}

@Test func parsesPNGPayload() throws {
    let bytes = Data(pngHeader + [1, 2, 3])
    let body: [String: Any] = ["type": "png", "dataUrl": "data:image/png;base64," + bytes.base64EncodedString()]
    #expect(try SharePayload.parse(body) == .png(bytes))
}

@Test func parsesURLPayload() throws {
    let body: [String: Any] = ["type": "url", "url": " https://coach.apemind.ai/u/runner "]
    #expect(try SharePayload.parse(body) == .url(URL(string: "https://coach.apemind.ai/u/runner")!))
}

@Test func rejectsBadPayloads() {
    #expect(throws: SharePayload.Problem.notAnObject) { try SharePayload.parse("hello") }
    #expect(throws: SharePayload.Problem.unknownType) { try SharePayload.parse(["type": "pdf"]) }
    #expect(throws: SharePayload.Problem.unknownType) { try SharePayload.parse(["url": "https://a.b"]) }
    #expect(throws: SharePayload.Problem.badImage) { try SharePayload.parse(["type": "png"]) }
    #expect(throws: SharePayload.Problem.badImage) {
        try SharePayload.parse(["type": "png", "dataUrl": "data:image/jpeg;base64," + Data(pngHeader).base64EncodedString()])
    }
    // right prefix, but the bytes are not a PNG
    #expect(throws: SharePayload.Problem.badImage) {
        try SharePayload.parse(["type": "png", "dataUrl": "data:image/png;base64," + Data("GIF89a".utf8).base64EncodedString()])
    }
    #expect(throws: SharePayload.Problem.badImage) { try SharePayload.parse(["type": "png", "dataUrl": "data:image/png;base64,"]) }
    for bad in ["javascript:alert(1)", "file:///etc/hosts", "weixin://dl", "not a url", "https://"] {
        #expect(throws: SharePayload.Problem.badURL) { try SharePayload.parse(["type": "url", "url": bad]) }
    }
    #expect(throws: SharePayload.Problem.badURL) { try SharePayload.parse(["type": "url", "url": 42]) }
}

@Test func refusesOversizedImageBeforeDecoding() {
    let huge = "data:image/png;base64," + String(repeating: "A", count: DashboardBridge.maxImageBytes / 3 * 4 + 100)
    #expect(throws: SharePayload.Problem.imageTooLarge) { try SharePayload.pngData(fromDataURL: huge) }
}

@Test func acceptsUppercasePrefix() throws {
    let bytes = Data(pngHeader)
    #expect(try SharePayload.pngData(fromDataURL: "DATA:IMAGE/PNG;BASE64," + bytes.base64EncodedString()) == bytes)
}

@Test func appFeelScriptLocksZoomButKeepsScrolling() {
    let script = DashboardBridge.appFeelScript
    #expect(script.contains("maximum-scale=1.0"))
    #expect(script.contains("user-scalable=no"))
    #expect(script.contains("-webkit-user-select: none"))
    #expect(script.contains("-webkit-touch-callout: none"))
    #expect(script.contains("gesturestart"))
    // form fields stay editable and selectable
    #expect(script.contains("input, textarea"))
    // panning is never disabled, only double-tap zoom
    #expect(script.contains("touch-action: manipulation"))
    #expect(!script.contains("touch-action: none"))
    #expect(!script.contains("overflow: hidden"))
}
