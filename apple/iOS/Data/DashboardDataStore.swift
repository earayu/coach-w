import CoachKit
import Foundation
import Observation

/// Keeps the athlete's dashboard on disk so the 「数据」 tab draws at once (COCH-35).
///
/// Stale-while-revalidate: the cached JSON is read off the main thread at launch and handed to
/// the web page as `window.__COACHW_BOOT_DATA__`; then `GET /v1/me/dashboard?year=all` runs in
/// the background, and a newer answer replaces the cache and goes to the open page. Disk, JSON
/// and script building never run on the main thread. The cache belongs to one site and account
/// (the signed-in account, or the athlete id and invite code); another account, or none, clears
/// it, and so do sign-out and account deletion (`wipe`).
@MainActor
@Observable
final class DashboardDataStore {
    static let shared = DashboardDataStore()

    /// The scripts that hand the page the newest known dashboard, built off the main thread.
    private(set) var boot: DashboardBridge.PreparedBootData?
    /// Bumped whenever `boot` changes, so the open page can be handed the new data.
    private(set) var generation = 0
    /// The disk cache has been looked at once for the current account; until then the page
    /// waits (a few milliseconds) so it never boots without data that was there.
    private(set) var isReady = false

    private let disk = DashboardDisk(cache: DashboardCache(directory: URL.applicationSupportDirectory))
    private var owner: DashboardCacheOwner?
    private var started = false
    private var bootJSON: Data?
    private var refreshing: Task<Void, Never>?
    /// Whether the current account's cache on disk lists any run, once the disk has been read.
    private var cacheCheck: (owner: DashboardCacheOwner, hasRuns: Task<Bool, Never>)?
    private var refreshID: UUID?
    private var lastRefresh: Date?
    /// Foreground returns and tab switches inside this window reuse the last answer.
    static let minRefreshInterval: TimeInterval = 30

    private init() {}

    private static func owner(for settings: AppSettings) -> DashboardCacheOwner? {
        settings.cacheOwner
    }

    /// Sign-out or account deletion (COCH-41): `dashboard_cache.json` is removed before this
    /// returns and nothing of the account stays in memory; a late answer for it is refused.
    func wipe() async {
        refreshing?.cancel()
        refreshing = nil
        refreshID = nil
        lastRefresh = nil
        bootJSON = nil
        boot = nil
        owner = nil
        cacheCheck = nil
        started = true
        isReady = true
        generation += 1
        _ = await disk.switchTo(nil)
    }

    /// The store holds `settings`' account and has read its cache: only then may the page boot
    /// with `boot`, so one account's data never reaches another account's page.
    func isReady(for settings: AppSettings) -> Bool {
        isReady && owner != nil && owner == Self.owner(for: settings)
    }

    /// Points the store at the current account: loads its cache, or clears the cache when the
    /// account changed or was removed. Cheap to call often.
    func use(_ settings: AppSettings) {
        let next = Self.owner(for: settings)
        guard !started || next != owner else { return }
        started = true
        owner = next
        refreshing?.cancel()
        refreshing = nil
        lastRefresh = nil
        bootJSON = nil
        boot = nil
        generation += 1
        isReady = next == nil
        let disk = disk
        // the disk actor forgets the old account first, so a late write for it is refused
        let read = Task { await disk.switchTo(next) }
        cacheCheck = next.map { ($0, Task { await read.value?.hasRuns ?? false }) }
        Task { [weak self] in
            let loaded = await read.value
            guard let self, let next, self.owner == next else { return }
            if self.bootJSON == nil, let loaded {
                self.bootJSON = loaded.json
                self.boot = loaded.scripts
                self.generation += 1
                diag("dashboard", "boot data from cache, \(loaded.json.count / 1024) KB")
            } else if loaded == nil, let session = settings.session, session.needsRefresh(at: .now) {
                // nothing cached to draw: the page will fetch with the token it is handed at
                // load, so an expired one is refreshed first (a cached page shows at once)
                _ = await settings.auth.validSession()
                guard self.owner == next else { return }
            }
            self.isReady = true
            self.refresh(settings)
        }
    }

    /// Whether `settings`' account has a cached dashboard on this phone that lists any run
    /// (COCH-50: a returning runner skips the first-run guide). Answers as soon as the disk has
    /// been read, never waiting for the network.
    func cachedDashboardHasRuns(for settings: AppSettings) async -> Bool {
        use(settings)
        guard let owner = Self.owner(for: settings), let check = cacheCheck, check.owner == owner else { return false }
        return await check.hasRuns.value
    }

    /// Fetches the dashboard in the background; skipped when one ran moments ago unless forced
    /// (e.g. after new runs were synced).
    func refresh(_ settings: AppSettings, force: Bool = false) {
        guard let owner, owner == Self.owner(for: settings) else { return }
        if !force, let lastRefresh, Date.now.timeIntervalSince(lastRefresh) < Self.minRefreshInterval { return }
        if refreshing != nil, !force { return }
        refreshing?.cancel()
        let base = settings.apiBaseURL
        guard ServerAddress.parse(base) != nil else { return }
        let disk = disk
        let id = UUID()
        refreshID = id
        refreshing = Task { [weak self] in
            defer { if self?.refreshID == id { self?.refreshing = nil } }
            do {
                // Bearer when signed in (a 401 refreshes once), the invite headers otherwise
                let (data, status) = try await settings.perform { try DashboardAPI.request(base: base, credentials: $0) }
                try Task.checkCancellation()
                // saved only while `owner` is still the disk's account (checked inside the actor)
                guard let fresh = try await disk.save(status: status, data: data, for: owner) else { return }
                guard let self, !Task.isCancelled, self.owner == owner else { return }
                self.lastRefresh = .now
                guard fresh.json != self.bootJSON else { return }
                self.bootJSON = fresh.json
                self.boot = fresh.scripts
                self.generation += 1
                diag("dashboard", "boot data refreshed")
            } catch {
                if Task.isCancelled { return }
                // the cached page stays up; the page itself shows any real problem
                diag("dashboard", "boot data refresh failed: \((error as? ProfileError).map { "\($0)" } ?? "network")")
            }
        }
    }
}

/// Every read, write and clear of the dashboard cache, one at a time and off the main thread.
/// It knows whose cache it is: a write for anyone else (a late answer after an account change
/// or sign-out) is dropped instead of putting their data back on disk.
private actor DashboardDisk {
    struct Loaded: Sendable {
        let json: Data
        let scripts: DashboardBridge.PreparedBootData
        /// Worked out here, off the main thread, with the rest.
        let hasRuns: Bool
    }

    private let cache: DashboardCache
    private var current: DashboardCacheOwner?

    init(cache: DashboardCache) { self.cache = cache }

    /// Makes `owner` the account on disk and returns its cached dashboard; anything else's is
    /// removed. `nil` signs out and removes the file.
    func switchTo(_ owner: DashboardCacheOwner?) -> Loaded? {
        current = owner
        guard let owner, let entry = cache.read(for: owner) else {
            cache.clear()
            return nil
        }
        guard let scripts = DashboardBridge.prepareBootData(json: entry.json, origin: owner.origin) else { return nil }
        return Loaded(json: entry.json, scripts: scripts, hasRuns: entry.hasRuns)
    }

    /// Checks a server answer and keeps it, unless `owner` is no longer the account on disk.
    func save(status: Int, data: Data, for owner: DashboardCacheOwner) throws -> Loaded? {
        guard owner == current else { return nil }
        let json = try DashboardAPI.decode(status: status, data: data)
        guard let scripts = DashboardBridge.prepareBootData(json: json, origin: owner.origin) else { return nil }
        try cache.write(json, for: owner)
        return Loaded(json: json, scripts: scripts, hasRuns: DashboardCache.Entry.hasRuns(json))
    }
}
