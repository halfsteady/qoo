import Foundation

// Build-only boundary. The sole implementation is a test double.
// An activation callback only signals when to check the window again.
typealias WindowTurn = ForegroundTurn<InputWindow, ActorID>

@MainActor protocol ForegroundPort: AnyObject {
    func permits(_ app: SharedApp) -> Bool
    func identifiesPerson(_ actor: ActorID) -> Bool
    func requestFront(_ window: InputWindow, at point: CGPoint, ready: @escaping @MainActor () -> Void)
    func check(_ window: InputWindow, action: DocumentAction) -> WindowTurn.Evidence
    func apply(_ action: DocumentAction, in window: InputWindow) -> Bool
}

@MainActor final class ForegroundRoute {
    private var turn = WindowTurn()
    private var port: (any ForegroundPort)?
    private var deadline: TimeInterval = 0
    private var finish: ((InputOutcome) -> Void)?
    var enabled: Bool { turn.enabled }

    func setLocally(_ port: (any ForegroundPort)?) {
        interrupt(.stop)
        self.port = port
        turn.setLocally(port != nil)
    }

    func permits(_ app: SharedApp) -> Bool {
        enabled && !InputWindow.eligible(app) && port?.permits(app) == true
    }

    func person(_ actor: ActorID) -> Bool {
        enabled && actor.who == 1 && port?.identifiesPerson(actor) == true
    }

    func interrupt(_ reason: WindowTurn.Block, id: UInt32? = nil) {
        if let id, turn.pending?.window.id != id && turn.active?.window.id != id { return }
        turn.interrupt(reason)
        if !enabled { port = nil }
        complete(.dropped)
    }

    func tick(_ now: TimeInterval) {
        if turn.pending != nil, now >= deadline { interrupt(.timeout) }
    }

    func needsNotice() -> Bool { turn.needsNotice() }

    private func complete(_ outcome: InputOutcome) {
        let callback = finish
        finish = nil
        callback?(outcome)
    }

    func click(_ window: InputWindow, at point: CGPoint, by actor: ActorID,
               now: @escaping () -> TimeInterval, current: @escaping (UInt32) -> InputWindow?,
               done: @escaping (InputOutcome) -> Void) {
        guard let port, person(actor), permits(window.app), let token = turn.begin(window, by: actor)
        else { return done(.denied) }
        deadline = now() + 0.300
        finish = done
        port.requestFront(window, at: point) { [weak self, weak port] in
            guard let self, let port, self.turn.pending === token else { return }
            let action = DocumentAction.click(point, point)
            let evidence = port.check(window, action: action)
            guard self.turn.pending === token else { return }
            guard current(window.id) == window, self.person(actor), now() < self.deadline else {
                return self.interrupt(.missingEvidence)
            }
            guard self.turn.confirm(token, evidence) else { return self.complete(.dropped) }
            guard port.apply(action, in: window) else { return self.interrupt(.lostFocus) }
            self.complete(.passed)
        }
    }

    // Never queue keys during activation or use them to request focus.
    func key(_ key: TextKey, in window: InputWindow, by actor: ActorID) -> InputOutcome {
        guard let port, person(actor), permits(window.app), turn.active != nil else { return .denied }
        let action = DocumentAction.key(key)
        let evidence = port.check(window, action: action)
        guard turn.accepts(window, by: actor, evidence) else { return .denied }
        guard port.apply(action, in: window) else { interrupt(.lostFocus); return .dropped }
        return .passed
    }
}
