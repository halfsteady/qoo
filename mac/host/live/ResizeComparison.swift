import Foundation

// Local opt-in only. Measure at publication, before the relay or viewer.
// A wait starts with the first resize, not the last picture of a still window.
@MainActor final class ResizeComparison {
    private var started = false
    private var changes = 0, answers = 0
    private var waiting: TimeInterval?
    private var longest: TimeInterval = 0

    private func result(_ name: String) -> String {
        let duration = answers == 0 ? "n/a" : "\(Int((longest * 1000).rounded())) ms"
        let pending = waiting == nil ? "" : ", still waiting for a picture"
        return "\(name) — \(changes) size changes, \(answers) answered before the next change, longest wait \(duration)\(pending)."
    }

    func attach(to session: WindowSession, report: @escaping (String) -> Void) {
        session.onResize = { [self] in
            guard started else { return }
            changes += 1
            if waiting == nil { waiting = ProcessInfo.processInfo.systemUptime }
        }
        session.onPicture = { [self, weak session] in
            guard let session else { return }
            if let waiting {
                longest = max(longest, ProcessInfo.processInfo.systemUptime - waiting)
                self.waiting = nil
                answers += 1
            }
            guard !started, let layout = session.layout else { return }
            started = true
            let source = layout.source, coded = layout.coded
            let format = session.useBGRA ? "BGRA" : "NV12 fallback"
            report("Capture \(format) \(source.width)×\(source.height), H.264 \(coded.width)×\(coded.height), corner \(session.corner) pt.")
            report("1 of 2 — Resize continuously for five seconds, then pause. The next test starts in 12 seconds.")
            DispatchQueue.main.asyncAfter(deadline: .now() + 12) { [weak self, weak session] in
                guard let self, let session, !session.peer.ended else { return }
                report(self.result("Immediate"))
                self.changes = 0
                self.answers = 0
                self.longest = 0
                self.waiting = nil
                session.deferResize = true
                report("2 of 2 — Repeat the same resize for five seconds, then pause.")
                DispatchQueue.main.asyncAfter(deadline: .now() + 12) { [weak self, weak session] in
                    guard let self, let session, !session.peer.ended else { return }
                    report(self.result("Deferred"))
                    session.onResize = nil
                    session.onPicture = nil
                    session.deferResize = false
                    report("Comparison finished. Sharing continues with immediate resize. Ctrl-C stops sharing.")
                }
            }
        }
    }
}
