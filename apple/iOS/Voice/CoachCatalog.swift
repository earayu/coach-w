import CoachKit
import Foundation
import Observation

/// The coaches the server offers, fetched in the background at launch and when the account
/// changes, so the coach tab and its 「换教练」 sheet open with the list already there.
@MainActor
@Observable
final class CoachCatalog {
    static let shared = CoachCatalog()

    private(set) var choices: [CoachChoice] = [.recommended]
    private(set) var isLoading = false
    private var loadedKey: String?
    private var loading: Task<Void, Never>?

    private init() {}

    /// The coach that will come next time.
    func selected(for settings: AppSettings) -> CoachChoice {
        CoachChoice.selected(saved: settings.voiceProvider, in: choices)
    }

    /// The name of the coach that will come next time, e.g. 「林教练」.
    func name(for settings: AppSettings) -> String { selected(for: settings).name }

    func refresh(_ settings: AppSettings, force: Bool = false) {
        let key = settings.accountKey
        guard settings.isConfigured else {
            loading?.cancel()
            choices = [.recommended]
            loadedKey = nil
            isLoading = false
            return
        }
        if !force, loadedKey == key || (loading != nil && isLoading) { return }
        loading?.cancel()
        isLoading = true
        loading = Task { [weak self] in
            let catalog = try? await TokenClient.fetchProviders(settings: settings)
            guard let self, !Task.isCancelled else { return }
            self.isLoading = false
            self.loading = nil
            guard let catalog else { return }
            self.loadedKey = key
            self.choices = catalog.coachChoices
            // a coach the server no longer offers would only fail to connect
            let effective = CoachChoice.effectiveID(saved: settings.voiceProvider, in: self.choices)
            if effective != settings.voiceProvider { settings.voiceProvider = effective }
        }
    }
}
