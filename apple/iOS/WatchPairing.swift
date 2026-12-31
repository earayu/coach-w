import Foundation
import Observation
import WatchConnectivity

/// Whether this iPhone has an Apple Watch paired (COCH-54). Only read, so that 「开始跑步」 on an
/// iPhone without a watch (an App Store reviewer's device) still brings the voice coach and says
/// plainly that recording a run needs the watch, instead of failing to launch a watch app that
/// is not there. Nothing is sent over the session. Activated at launch.
@MainActor
@Observable
final class WatchPairing: NSObject {
    static let shared = WatchPairing()

    /// nil until the session has activated (or while it activates again for another watch).
    private(set) var isPaired: Bool?

    /// The one check before asking the watch to start a workout (the 「开始跑步」 button and the
    /// coach's `start_workout` tool): only with a watch known to be paired.
    var canStartWatch: Bool { isPaired == true }

    /// Shown as 「未连接 Apple Watch」 only once known, so a paired watch never flashes it.
    var isKnownUnpaired: Bool { isPaired == false }

    /// The coach's `start_workout` answer on an iPhone without a watch.
    static let noWatchToolReply =
        #"{"ok":false,"reason":"no apple watch paired; voice coaching works without a watch, recording a run needs an Apple Watch"}"#

    func activate() {
        guard WCSession.isSupported() else {
            isPaired = false
            return
        }
        let session = WCSession.default
        guard session.delegate == nil else { return }
        session.delegate = self
        session.activate()
    }

    private func set(_ paired: Bool?) {
        if isPaired != paired { diag("phone", "apple watch paired: \(paired.map(String.init) ?? "unknown")") }
        isPaired = paired
    }

    /// `isPaired` means something only on an activated session.
    private nonisolated func readIfActivated(_ session: WCSession) {
        guard session.activationState == .activated else { return }
        let paired = session.isPaired
        Task { @MainActor in self.set(paired) }
    }
}

extension WatchPairing: WCSessionDelegate {
    nonisolated func session(
        _ session: WCSession, activationDidCompleteWith activationState: WCSessionActivationState, error: Error?
    ) {
        guard error == nil, activationState == .activated else {
            Task { @MainActor in diag("phone", "watch session did not activate: \(error?.localizedDescription ?? "state \(activationState.rawValue)")") }
            return
        }
        readIfActivated(session)
    }

    nonisolated func sessionWatchStateDidChange(_ session: WCSession) {
        readIfActivated(session)
    }

    nonisolated func sessionDidBecomeInactive(_ session: WCSession) {}

    /// Switching to another watch: unknown until the session has activated again for it.
    nonisolated func sessionDidDeactivate(_ session: WCSession) {
        Task { @MainActor in
            self.set(nil)
            WCSession.default.activate()
        }
    }
}
