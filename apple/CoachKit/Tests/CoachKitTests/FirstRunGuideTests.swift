import Testing

@testable import CoachKit

private let newRunner = FirstRunGuide.Facts(isSignedIn: true, hasLocalRuns: false, syncEnabled: false)

@Test func staysOutOfTheWayWhileSignedOut() {
    var guide = FirstRunGuide(isCompleted: false)
    #expect(guide.phase == .signedOut)
    #expect(guide.handle(.account(.init(isSignedIn: false, hasLocalRuns: false, syncEnabled: false))) == [])
    #expect(guide.phase == .signedOut)
    #expect(!guide.isPresented)
}

@Test func brandNewRunnerIsGuidedFromConnectToTheDataTab() {
    var guide = FirstRunGuide(isCompleted: false)
    #expect(guide.handle(.account(newRunner)) == [.checkHealthAccess])
    #expect(guide.phase == .checking)
    // covered while HealthKit answers, so the empty dashboard never flashes by
    #expect(guide.isPresented)
    #expect(guide.handle(.healthAccess(needsRequest: true)) == [])
    #expect(guide.phase == .prompt)
    #expect(guide.handle(.connectTapped) == [.connectHealth])
    #expect(guide.phase == .connecting)
    let found = FirstRunGuide.Progress(stage: .reading, done: 3, total: 42)
    guide.handle(.progress(found))
    #expect(guide.phase == .syncing(found))
    let sent = FirstRunGuide.Progress(stage: .uploading, done: 20, total: 42)
    guide.handle(.progress(sent))
    #expect(guide.phase == .syncing(sent))
    #expect(guide.handle(.syncFinished(runs: 42)) == [.markCompleted, .showDataTab, .endCelebrationLater])
    #expect(guide.phase == .celebrating(runs: 42))
    #expect(guide.isCompleted)
    guide.handle(.celebrationEnded)
    #expect(guide.phase == .hidden)
    #expect(!guide.isPresented)
}

@Test func completedGuideIsNeverShownAgain() {
    var guide = FirstRunGuide(isCompleted: true)
    #expect(guide.handle(.account(newRunner)) == [])
    #expect(guide.phase == .hidden)
    // not even after signing out and in again
    guide.handle(.account(.init(isSignedIn: false, hasLocalRuns: false, syncEnabled: false)))
    #expect(guide.handle(.account(newRunner)) == [])
    #expect(guide.phase == .hidden)
}

@Test func returningRunnerSkipsTheGuideWithoutAskingHealthKit() {
    for facts in [
        FirstRunGuide.Facts(isSignedIn: true, hasLocalRuns: true, syncEnabled: false),
        FirstRunGuide.Facts(isSignedIn: true, hasLocalRuns: false, syncEnabled: true),
    ] {
        var guide = FirstRunGuide(isCompleted: false)
        #expect(guide.handle(.account(facts)) == [])
        #expect(guide.phase == .hidden)
        #expect(!guide.isPresented)
    }
}

@Test func healthAccessAlreadyDecidedSkipsTheGuide() {
    var guide = FirstRunGuide(isCompleted: false)
    guide.handle(.account(newRunner))
    guide.handle(.healthAccess(needsRequest: false))
    #expect(guide.phase == .hidden)
    #expect(!guide.isCompleted)
}

@Test func lateHealthAnswerAfterSignOutIsIgnored() {
    var guide = FirstRunGuide(isCompleted: false)
    guide.handle(.account(newRunner))
    guide.handle(.account(.init(isSignedIn: false, hasLocalRuns: false, syncEnabled: false)))
    #expect(guide.handle(.healthAccess(needsRequest: true)) == [])
    #expect(guide.phase == .signedOut)
}

@Test func skippingRemembersAndShowsTheDataTab() {
    var guide = FirstRunGuide(isCompleted: false)
    guide.handle(.account(newRunner))
    guide.handle(.healthAccess(needsRequest: true))
    #expect(guide.handle(.skipped) == [.markCompleted, .showDataTab])
    #expect(guide.phase == .hidden)
    #expect(guide.isCompleted)
    // the import never started; nothing left to do
    #expect(guide.handle(.connectTapped) == [])
}

@Test func skippingMidSyncLetsTheImportFinishQuietly() {
    var guide = FirstRunGuide(isCompleted: false)
    guide.handle(.account(newRunner))
    guide.handle(.healthAccess(needsRequest: true))
    guide.handle(.connectTapped)
    guide.handle(.progress(.init(stage: .uploading, done: 5, total: 30)))
    #expect(guide.handle(.skipped) == [.markCompleted, .showDataTab])
    #expect(guide.handle(.progress(.init(stage: .uploading, done: 6, total: 30))) == [])
    #expect(guide.handle(.syncFinished(runs: 30)) == [])
    #expect(guide.phase == .hidden)
}

@Test func failedImportHandsOverToTheDataTab() {
    var guide = FirstRunGuide(isCompleted: false)
    guide.handle(.account(newRunner))
    guide.handle(.healthAccess(needsRequest: true))
    guide.handle(.connectTapped)
    #expect(guide.handle(.syncFailed) == [.markCompleted, .showDataTab])
    #expect(guide.phase == .hidden)
    #expect(guide.isCompleted)
}

@Test func accountRefreshMidImportKeepsTheGuideUp() {
    var guide = FirstRunGuide(isCompleted: false)
    guide.handle(.account(newRunner))
    guide.handle(.healthAccess(needsRequest: true))
    guide.handle(.connectTapped)
    // sync turned itself on during the import: still the same first run
    #expect(guide.handle(.account(.init(isSignedIn: true, hasLocalRuns: true, syncEnabled: true))) == [])
    #expect(guide.phase == .connecting)
}

@Test func progressOutsideAnImportChangesNothing() {
    var guide = FirstRunGuide(isCompleted: false)
    guide.handle(.account(newRunner))
    guide.handle(.healthAccess(needsRequest: true))
    guide.handle(.progress(.init(stage: .reading, done: 1, total: 2)))
    #expect(guide.phase == .prompt)
}

@Test func guideCopyTellsTheRunnerWhatIsHappening() {
    #expect(FirstRunCopy.progress(.init(stage: .reading, done: 1, total: 42)) == "已发现 42 次跑步，正在点亮你的轨迹…")
    #expect(FirstRunCopy.progress(.init(stage: .uploading, done: 42, total: 42)) == "已同步 42 次跑步…")
    #expect(FirstRunCopy.celebration(runs: 42) == "点亮了 42 次跑步")
    #expect(FirstRunCopy.celebration(runs: 0).contains("第一次"))
    #expect(FirstRunCopy.detail.contains("200 米"))
    #expect(FirstRunGuide.Progress(stage: .uploading, done: 5, total: 0).fraction == 0)
    #expect(FirstRunGuide.Progress(stage: .uploading, done: 9, total: 4).fraction == 1)
}
