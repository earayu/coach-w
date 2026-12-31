import Foundation
import Observation
import WatchConnectivity

/// Whether this iPhone has an Apple Watch paired (COCH-54). Only read so that 「开始跑步」 on an
/// iPhone without a watch (an App Store reviewer's device) still brings the voice coach and says
/// plainly that recording a run needs the watch, instead of failing to launch a watch app that
/// is not there. Nothing is sent over the session.
@MainActor
@Observable
final class WatchPairing: NSObject {
    static let shared = WatchPairing()

    /// nil until the session has activated: treated as paired, so nothing changes for a runner
    /// with a watch while the answer is on its way.
    private(set) var isPaired: Bool?

    var isKnownUnpaired: Bool { isPaired == false }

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

    private nonisolated func update(_ session: WCSession) {
        let paired = session.isPaired
        Task { @MainActor in
            if self.isPaired != paired { diag("phone", "apple watch paired: \(paired)") }
            self.isPaired = paired
        }
    }
}

extension WatchPairing: WCSessionDelegate {
    nonisolated func session(
        _ session: WCSession, activationDidCompleteWith activationState: WCSessionActivationState, error: Error?
    ) {
        update(session)
    }

    nonisolated func sessionWatchStateDidChange(_ session: WCSession) {
        update(session)
    }

    nonisolated func sessionDidBecomeInactive(_ session: WCSession) {}

    /// Switching to another watch: activate again for the new one.
    nonisolated func sessionDidDeactivate(_ session: WCSession) {
        session.activate()
        update(session)
    }
}
