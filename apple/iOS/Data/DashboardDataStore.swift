import CoachKit
import Foundation
import Observation

/// Keeps the athlete's dashboard on disk so the 「数据」 tab draws at once (COCH-35).
///
/// Stale-while-revalidate: the cached JSON is read off the main thread at launch and handed to
/// the web page as `window.__COACHW_BOOT_DATA__`; then `GET /v1/me/dashboard?year=all` runs in
/// the background, and a newer answer replaces the cache and goes to the open page. Disk and
/// network never block the main thread. The cache belongs to one athlete id and invite code; a
/// different invite code (another account) or none clears it.
@MainActor
@Observable
final class DashboardDataStore {
    static let shared = DashboardDataStore()

    /// The dashboard JSON to boot the page with, newest known.
    private(set) var bootJSON: Data?
    /// Bumped whenever `bootJSON` changes, so the open page can be handed the new data.
    private(set) var generation = 0
    /// The disk cache has been looked at once for the current account; until then the page
    /// waits (a few milliseconds) so it never boots without data that was there.
    private(set) var isReady = false

    private let cache = DashboardCache(directory: URL.applicationSupportDirectory)
    private var owner: DashboardCacheOwner?
    private var started = false
    private var refreshing: Task<Void, Never>?
    private var refreshID: UUID?
    private var lastRefresh: Date?
    /// Foreground returns and tab switches inside this window reuse the last answer.
    static let minRefreshInterval: TimeInterval = 30

    private init() {}

    /// Points the store at the current account: loads its cache, or clears the cache when the
    /// account changed or was removed. Cheap to call often.
    func use(_ settings: AppSettings) {
        let next = settings.isConfigured
            ? DashboardCacheOwner(athleteID: settings.athleteID, inviteCode: settings.trimmedInviteCode)
            : nil
        guard !started || next != owner else { return }
        started = true
        let previous = owner
        owner = next
        refreshing?.cancel()
        refreshing = nil
        lastRefresh = nil
        bootJSON = nil
        generation += 1
        let cache = cache
        guard let next else {
            isReady = true
            // signed out, or the invite code was removed: nothing of theirs stays behind
            if previous != nil { Task.detached(priority: .utility) { cache.clear() } }
            return
        }
        isReady = false
        Task { [weak self] in
            let entry = await Task.detached(priority: .userInitiated) { () -> DashboardCache.Entry? in
                // another account's file is useless now: drop it
                let entry = cache.read(for: next)
                if entry == nil { cache.clear() }
                return entry
            }.value
            guard let self, self.owner == next else { return }
            if self.bootJSON == nil, let entry {
                self.bootJSON = entry.json
                self.generation += 1
                diag("dashboard", "boot data from cache, \(entry.json.count / 1024) KB")
            }
            self.isReady = true
            self.refresh(settings)
        }
    }

    /// Fetches the dashboard in the background; skipped when one ran moments ago unless forced
    /// (e.g. after new runs were synced).
    func refresh(_ settings: AppSettings, force: Bool = false) {
        guard let owner, settings.isConfigured else { return }
        if !force, let lastRefresh, Date.now.timeIntervalSince(lastRefresh) < Self.minRefreshInterval { return }
        if refreshing != nil, !force { return }
        refreshing?.cancel()
        let request: URLRequest
        do {
            request = try DashboardAPI.request(
                base: settings.apiBaseURL, inviteCode: settings.trimmedInviteCode, athleteID: settings.athleteID
            )
        } catch {
            return
        }
        let cache = cache
        let id = UUID()
        refreshID = id
        refreshing = Task { [weak self] in
            defer { if self?.refreshID == id { self?.refreshing = nil } }
            do {
                let (data, response) = try await URLSession.shared.data(for: request)
                let status = (response as? HTTPURLResponse)?.statusCode ?? 0
                let json = try await Task.detached(priority: .utility) {
                    let json = try DashboardAPI.decode(status: status, data: data)
                    try cache.write(json, for: owner)
                    return json
                }.value
                // a late answer for an account that is no longer signed in is dropped
                guard let self, !Task.isCancelled, self.owner == owner else { return }
                self.lastRefresh = .now
                guard json != self.bootJSON else { return }
                self.bootJSON = json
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
