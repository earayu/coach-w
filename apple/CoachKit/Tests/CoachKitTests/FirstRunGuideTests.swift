import Foundation
import Testing

@testable import CoachKit

private func facts(
    _ account: String? = "site|account:a", completed: Bool = false, localRuns: Bool = false, syncOn: Bool = false
) -> FirstRunGuide.Facts {
    FirstRunGuide.Facts(accountKey: account, isCompleted: completed, hasLocalRuns: localRuns, syncEnabled: syncOn)
}

private let signedOut = facts(nil)

/// A brand-new account up to the connect screen.
private func promptedGuide(_ account: String = "site|account:a") -> FirstRunGuide {
    var guide = FirstRunGuide()
    guide.handle(.account(facts(account)))
    guide.handle(.healthAccess(needsRequest: true))
    guide.handle(.cachedDashboard(hasRuns: false))
    return guide
}

// MARK: Who sees it

@Test func staysOutOfTheWayWhileSignedOut() {
    var guide = FirstRunGuide()
    #expect(guide.phase == .signedOut)
    #expect(guide.handle(.account(signedOut)) == [])
    #expect(guide.phase == .signedOut)
    #expect(!guide.isPresented)
}

@Test func brandNewRunnerIsGuidedFromConnectToTheDataTab() {
    var guide = FirstRunGuide()
    #expect(guide.handle(.account(facts())) == [.checkHealthAccess, .checkCachedDashboard])
    #expect(guide.phase == .checking)
    guide.handle(.healthAccess(needsRequest: true))
    #expect(guide.phase == .checking, "waits for the cached dashboard too")
    guide.handle(.cachedDashboard(hasRuns: false))
    #expect(guide.phase == .prompt)
    #expect(guide.isPresented)
    #expect(guide.handle(.connectTapped) == [.connectHealth])
    #expect(guide.phase == .connecting)
    let found = FirstRunGuide.Progress(stage: .reading, done: 3, total: 42)
    guide.handle(.progress(found))
    #expect(guide.phase == .syncing(found))
    let sent = FirstRunGuide.Progress(stage: .uploading, done: 20, total: 42)
    guide.handle(.progress(sent))
    #expect(guide.phase == .syncing(sent))
    #expect(guide.handle(.importFinished(.imported(runs: 42)))
        == [.markCompleted(accountKey: "site|account:a"), .showDataTab, .endClosingBeatLater])
    #expect(guide.phase == .celebrating(runs: 42))
    guide.handle(.closingBeatEnded)
    #expect(guide.phase == .hidden)
    #expect(!guide.isPresented)
}

/// Checking never covers the app: a returning runner's dashboard is on screen from frame one.
@Test func checkingDoesNotCoverTheApp() {
    var guide = FirstRunGuide()
    guide.handle(.account(facts()))
    #expect(guide.phase == .checking)
    #expect(!guide.isPresented)
}

@Test func cachedDashboardWithRunsSkipsTheGuide() {
    // whichever answer comes first
    var guide = FirstRunGuide()
    guide.handle(.account(facts()))
    guide.handle(.cachedDashboard(hasRuns: true))
    #expect(guide.phase == .hidden)
    #expect(guide.handle(.healthAccess(needsRequest: true)) == [])
    #expect(guide.phase == .hidden)

    var other = FirstRunGuide()
    other.handle(.account(facts()))
    other.handle(.healthAccess(needsRequest: true))
    #expect(other.phase == .checking)
    other.handle(.cachedDashboard(hasRuns: true))
    #expect(other.phase == .hidden)
    #expect(!other.isPresented)
}

@Test func healthAccessAlreadyDecidedSkipsTheGuide() {
    var guide = FirstRunGuide()
    guide.handle(.account(facts()))
    guide.handle(.healthAccess(needsRequest: false))
    #expect(guide.phase == .hidden)
}

@Test func returningRunnerSkipsWithoutAskingAnything() {
    for known in [facts(completed: true), facts(localRuns: true), facts(syncOn: true)] {
        var guide = FirstRunGuide()
        #expect(guide.handle(.account(known)) == [])
        #expect(guide.phase == .hidden)
        #expect(!guide.isPresented)
    }
}

// MARK: Accounts

@Test func sameAccountSignedInAgainIsNotGuidedTwice() {
    var guide = promptedGuide()
    #expect(guide.handle(.skipped) == [.markCompleted(accountKey: "site|account:a"), .showDataTab])
    guide.handle(.account(signedOut))
    #expect(guide.phase == .signedOut)
    // the app remembers the account as completed (FirstRunCompletions)
    #expect(guide.handle(.account(facts(completed: true))) == [])
    #expect(guide.phase == .hidden)
}

@Test func anotherAccountStartsAFreshGuide() {
    var guide = promptedGuide("site|account:a")
    guide.handle(.skipped)
    guide.handle(.account(facts("site|account:b")))
    #expect(guide.phase == .checking)
    #expect(guide.accountKey == "site|account:b")
    guide.handle(.healthAccess(needsRequest: true))
    guide.handle(.cachedDashboard(hasRuns: false))
    #expect(guide.phase == .prompt)
}

@Test func lateAnswersForAnEarlierAccountAreDropped() {
    var guide = FirstRunGuide()
    guide.handle(.account(facts("site|account:a")))
    let first = guide.generation
    guide.handle(.healthAccess(needsRequest: true), generation: first)
    guide.handle(.cachedDashboard(hasRuns: false), generation: first)
    guide.handle(.connectTapped)
    // A signs out mid-import, B signs in
    guide.handle(.account(signedOut))
    guide.handle(.account(facts("site|account:b")))
    #expect(guide.generation != first)
    #expect(guide.phase == .checking)
    // A's import ends (cut short by the sign-out) and its checks answer late
    #expect(guide.handle(.importFinished(.imported(runs: 0)), generation: first) == [])
    #expect(guide.handle(.healthAccess(needsRequest: false), generation: first) == [])
    #expect(guide.handle(.closingBeatEnded, generation: first) == [])
    #expect(guide.phase == .checking)
    // B's own answers still count
    guide.handle(.healthAccess(needsRequest: true), generation: guide.generation)
    guide.handle(.cachedDashboard(hasRuns: false), generation: guide.generation)
    #expect(guide.phase == .prompt)
}

@Test func lateHealthAnswerAfterSignOutIsIgnored() {
    var guide = FirstRunGuide()
    guide.handle(.account(facts()))
    let gen = guide.generation
    guide.handle(.account(signedOut))
    #expect(guide.handle(.healthAccess(needsRequest: true), generation: gen) == [])
    #expect(guide.phase == .signedOut)
}

@Test func sameAccountRefreshMidImportKeepsTheGuideUp() {
    var guide = promptedGuide()
    guide.handle(.connectTapped)
    // sync turned itself on during the import: still the same first run
    #expect(guide.handle(.account(facts(localRuns: true, syncOn: true))) == [])
    #expect(guide.phase == .connecting)
}

@Test func completionsAreKeptPerAccountAndForgottenOnDeletion() {
    var record = FirstRunCompletions()
    record.mark("site|account:a")
    #expect(record.contains("site|account:a"))
    #expect(!record.contains("site|account:b"))
    // an invite account's key holds its code: only a hash is stored
    record.mark("site|invite:secret-code")
    #expect(!record.stored.contains { $0.contains("secret") || $0.contains("account") })
    record.forget("site|account:a")
    #expect(!record.contains("site|account:a"))
    #expect(record.contains("site|invite:secret-code"))
    // restored from what was stored
    #expect(FirstRunCompletions(stored: record.stored).contains("site|invite:secret-code"))
    // bounded, oldest out first
    for i in 0..<(FirstRunCompletions.limit + 5) { record.mark("k\(i)") }
    #expect(record.stored.count == FirstRunCompletions.limit)
    #expect(record.contains("k\(FirstRunCompletions.limit + 4)"))
    #expect(!record.contains("k0"))
}

// MARK: Import outcomes

/// Reading not allowed looks the same as no runs: a quiet line, never a celebration.
@Test func emptyImportIsNotCelebrated() {
    var guide = promptedGuide()
    guide.handle(.connectTapped)
    #expect(guide.handle(.importFinished(.empty))
        == [.markCompleted(accountKey: "site|account:a"), .showDataTab, .endClosingBeatLater])
    #expect(guide.phase == .noRunsYet)
    guide.handle(.closingBeatEnded)
    #expect(guide.phase == .hidden)
}

/// Reading denied, then allowed in the Health app later: 「立即同步」 still imports everything.
@Test func emptyHistoryImportIsTriedAgainInFull() {
    #expect(!RunningSyncPlan.historyImported(afterReading: 0))
    #expect(RunningSyncPlan.historyImported(afterReading: 1))
    // the flag stays unset after an empty read, so the next sync is a full one
    #expect(RunningSyncPlan.next(isEnabled: true, historyImported: nil) == .history)
    #expect(RunningSyncPlan.next(isEnabled: true, historyImported: true) == .incremental)
}

/// Health returned runs but none converted (no distance: 「体能训练」 allowed, 「步行+跑步距离」
/// not): treated as no runs, never 「点亮了 0 次跑步」, and the history stays unimported.
@Test func runsThatConvertToNothingAreNotCelebrated() {
    var guide = promptedGuide()
    guide.handle(.connectTapped)
    #expect(guide.handle(.importFinished(.imported(runs: 0)))
        == [.markCompleted(accountKey: "site|account:a"), .showDataTab, .endClosingBeatLater])
    #expect(guide.phase == .noRunsYet)
    // RunningPageSync counts converted runs: 1 read from Health, 0 usable
    #expect(!RunningSyncPlan.historyImported(afterReading: 0))
    #expect(RunningSyncPlan.next(isEnabled: true, historyImported: nil) == .history)
}

@Test func failedOrBusyImportHandsOverToTheDataTab() {
    for result in [HealthImportResult.failed, .busy] {
        var guide = promptedGuide()
        guide.handle(.connectTapped)
        #expect(guide.handle(.importFinished(result)) == [.markCompleted(accountKey: "site|account:a"), .showDataTab])
        #expect(guide.phase == .hidden)
    }
}

@Test func cancelledImportLeavesTheAccountUnfinished() {
    var guide = promptedGuide()
    guide.handle(.connectTapped)
    #expect(guide.handle(.importFinished(.cancelled)) == [])
    #expect(guide.phase == .hidden)
}

@Test func skippingRemembersAndShowsTheDataTab() {
    var guide = promptedGuide()
    #expect(guide.handle(.skipped) == [.markCompleted(accountKey: "site|account:a"), .showDataTab])
    #expect(guide.phase == .hidden)
    #expect(guide.handle(.connectTapped) == [])
}

@Test func skippingMidSyncLetsTheImportFinishQuietly() {
    var guide = promptedGuide()
    guide.handle(.connectTapped)
    guide.handle(.progress(.init(stage: .uploading, done: 5, total: 30)))
    #expect(guide.handle(.skipped) == [.markCompleted(accountKey: "site|account:a"), .showDataTab])
    #expect(guide.handle(.progress(.init(stage: .uploading, done: 6, total: 30))) == [])
    #expect(guide.handle(.importFinished(.imported(runs: 30))) == [])
    #expect(guide.phase == .hidden)
}

@Test func progressOutsideAnImportChangesNothing() {
    var guide = promptedGuide()
    guide.handle(.progress(.init(stage: .reading, done: 1, total: 2)))
    #expect(guide.phase == .prompt)
}

// MARK: Cache and copy

@Test func cachedDashboardCountsOnlyWhenItListsRuns() {
    #expect(DashboardCache.Entry.hasRuns(Data(#"{"summary":{},"runs":[{"id":"r1"}]}"#.utf8)))
    #expect(!DashboardCache.Entry.hasRuns(Data(#"{"summary":{},"runs":[]}"#.utf8)))
    #expect(!DashboardCache.Entry.hasRuns(Data(#"{"summary":{}}"#.utf8)))
    #expect(!DashboardCache.Entry.hasRuns(Data("not json".utf8)))
}

@Test func cachedDashboardOnDiskIsReadPerOwner() throws {
    let dir = FileManager.default.temporaryDirectory.appending(path: "first-run-\(UUID().uuidString)")
    defer { try? FileManager.default.removeItem(at: dir) }
    let cache = DashboardCache(directory: dir)
    let owner = DashboardCacheOwner(site: URL(string: "https://coach.apemind.ai")!, athleteID: "a", inviteCode: "account:1")
    try cache.write(Data(#"{"runs":[{"id":"r1"}]}"#.utf8), for: owner)
    #expect(cache.read(for: owner)?.hasRuns == true)
    let stranger = DashboardCacheOwner(site: URL(string: "https://coach.apemind.ai")!, athleteID: "b", inviteCode: "account:2")
    #expect(cache.read(for: stranger) == nil)
}

@Test func guideCopyTellsTheRunnerWhatIsHappening() {
    #expect(FirstRunCopy.progress(.init(stage: .reading, done: 1, total: 42)) == "已发现 42 次跑步，正在点亮你的轨迹…")
    #expect(FirstRunCopy.progress(.init(stage: .uploading, done: 42, total: 42)) == "已同步 42 次跑步…")
    #expect(FirstRunCopy.celebration(runs: 42) == "点亮了 42 次跑步")
    #expect(!FirstRunCopy.noRunsYet.contains("点亮"))
    #expect(FirstRunCopy.detail.contains("200 米"))
    #expect(FirstRunGuide.Progress(stage: .uploading, done: 5, total: 0).fraction == 0)
    #expect(FirstRunGuide.Progress(stage: .uploading, done: 9, total: 4).fraction == 1)
}
