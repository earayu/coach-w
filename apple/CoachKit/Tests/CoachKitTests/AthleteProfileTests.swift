import Foundation
import Testing

@testable import CoachKit

private func json(_ changes: ProfileChanges) throws -> [String: Any] {
    let data = try JSONEncoder().encode(changes)
    return try #require(try JSONSerialization.jsonObject(with: data, options: [.fragmentsAllowed]) as? [String: Any])
}

@Test func decodesServerProfile() throws {
    let body = Data(#"{"handle":"runner","display_name":"小跑","is_public":true,"privacy_trim_m":300}"#.utf8)
    let profile = try ProfileAPI.decode(status: 200, data: body)
    #expect(profile == AthleteProfile(handle: "runner", displayName: "小跑", isPublic: true, privacyTrimM: 300))
}

@Test func decodesNewAthleteWithNullHandle() throws {
    let body = Data(#"{"handle":null,"display_name":"","is_public":false,"privacy_trim_m":200}"#.utf8)
    #expect(try ProfileAPI.decode(status: 200, data: body) == .new)
}

@Test func mapsErrorStatuses() {
    #expect(throws: ProfileError.unknownInvite) { try ProfileAPI.decode(status: 401, data: Data()) }
    #expect(throws: ProfileError.otherInvite) { try ProfileAPI.decode(status: 403, data: Data()) }
    #expect(throws: ProfileError.unavailable) { try ProfileAPI.decode(status: 404, data: Data()) }
    #expect(throws: ProfileError.handleTaken) { try ProfileAPI.decode(status: 409, data: Data()) }
    #expect(throws: ProfileError.server(502)) { try ProfileAPI.decode(status: 502, data: Data()) }
    #expect(throws: ProfileError.badResponse) { try ProfileAPI.decode(status: 200, data: Data("<html>".utf8)) }
    #expect(throws: ProfileError.rejected(#"{"detail":[]}"#)) {
        try ProfileAPI.decode(status: 422, data: Data(#"{"detail":[]}"#.utf8))
    }
}

@Test func errorMessagesAvoidJargon() {
    let all: [ProfileError] = [
        .invalidBaseURL, .unknownInvite, .otherInvite, .handleTaken, .rejected("x"), .unavailable, .server(500), .badResponse,
    ]
    for error in all {
        #expect(!error.message.isEmpty)
        for word in ["Token", "API", "HTTP", "JSON", "422", "500"] { #expect(!error.message.contains(word)) }
    }
}

@Test func requestsCarryCredentialsInHeadersOnly() throws {
    let request = try ProfileAPI.getRequest(base: " https://coach.example.com \n", inviteCode: " code-1\n", athleteID: "a-1")
    #expect(request.httpMethod == "GET")
    #expect(request.url?.absoluteString == "https://coach.example.com/v1/me/profile")
    #expect(request.url?.query == nil)
    #expect(request.value(forHTTPHeaderField: "X-Invite-Code") == "code-1")
    #expect(request.value(forHTTPHeaderField: "X-Athlete-Id") == "a-1")
    #expect(request.httpBody == nil)
}

@Test func patchSendsJSONBody() throws {
    let request = try ProfileAPI.patchRequest(
        ProfileChanges(isPublic: true), base: "https://coach.example.com", inviteCode: "c", athleteID: "a"
    )
    #expect(request.httpMethod == "PATCH")
    #expect(request.value(forHTTPHeaderField: "Content-Type") == "application/json")
    let body = try #require(request.httpBody)
    #expect(try JSONSerialization.jsonObject(with: body) as? [String: Bool] == ["is_public": true])
}

@Test func rejectsBadBaseURL() {
    #expect(throws: ProfileError.invalidBaseURL) { try ProfileAPI.getRequest(base: "coach.example.com", inviteCode: "c", athleteID: "a") }
    #expect(throws: ProfileError.invalidBaseURL) { try ProfileAPI.getRequest(base: "", inviteCode: "c", athleteID: "a") }
}

@Test func changesSendOnlyEditedFields() throws {
    let old = AthleteProfile(handle: "runner", displayName: "小跑", isPublic: false, privacyTrimM: 200)
    var new = old
    new.isPublic = true
    let changes = ProfileChanges(from: old, to: new)
    #expect(try json(changes) as? [String: Bool] == ["is_public": true])
    #expect(ProfileChanges(from: old, to: old).isEmpty)
    #expect(try json(ProfileChanges(from: old, to: old)).isEmpty)
}

@Test func changesNormalizeHandleAndName() throws {
    var new = AthleteProfile.new
    new.handle = "  Runner_01 "
    new.displayName = "  小跑 \n"
    let body = try json(ProfileChanges(from: .new, to: new))
    #expect(body["handle"] as? String == "runner_01")
    #expect(body["display_name"] as? String == "小跑")
    #expect(body.count == 2)
}

@Test func emptiedHandleSendsExplicitNull() throws {
    let old = AthleteProfile(handle: "runner", displayName: "", isPublic: false, privacyTrimM: 200)
    var new = old
    new.handle = "   "
    let changes = ProfileChanges(from: old, to: new)
    #expect(changes.handle == .clear)
    let text = String(decoding: try JSONEncoder().encode(changes), as: UTF8.self)
    #expect(text == #"{"handle":null}"#)
}

@Test func handleRulesMatchServer() {
    #expect(ProfileHandle.problem("runner") == nil)
    #expect(ProfileHandle.problem("a1") == nil)
    #expect(ProfileHandle.problem("run_ner-2") == nil)
    #expect(ProfileHandle.problem(String(repeating: "a", count: 30)) == nil)
    #expect(ProfileHandle.problem("") == .tooShort)
    #expect(ProfileHandle.problem("a") == .tooShort)
    #expect(ProfileHandle.problem(String(repeating: "a", count: 31)) == .tooLong)
    #expect(ProfileHandle.problem("_runner") == .badFirstCharacter)
    #expect(ProfileHandle.problem("-runner") == .badFirstCharacter)
    #expect(ProfileHandle.problem("Runner") == .badCharacters)
    #expect(ProfileHandle.problem("跑者") == .badCharacters)
    #expect(ProfileHandle.problem("run ner") == .badCharacters)
    #expect(ProfileHandle.problem("run.ner") == .badCharacters)
    #expect(ProfileHandle.problem("admin") == .reserved)
    #expect(ProfileHandle.problem("coach-w") == .reserved)
    #expect(ProfileHandle.normalize("  RuNNer \n") == "runner")
}

@Test func siteLinks() {
    let base = URL(string: "https://coach.example.com/some/path?x=1")!
    #expect(CoachSite.dashboard(base: base).absoluteString == "https://coach.example.com/app/dashboard")
    #expect(CoachSite.publicPage(base: base, handle: " Runner ")?.absoluteString == "https://coach.example.com/u/runner")
    #expect(CoachSite.publicPage(base: base, handle: "a/b") == nil)
    #expect(CoachSite.publicPage(base: base, handle: "") == nil)
    let lan = URL(string: "http://192.168.1.10:8000")!
    #expect(CoachSite.dashboard(base: lan).absoluteString == "http://192.168.1.10:8000/app/dashboard")
    #expect(CoachSite.dashboard(base: CoachSite.defaultBase).absoluteString == "https://coach.apemind.ai/app/dashboard")
}
