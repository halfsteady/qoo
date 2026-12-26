// One connection. Window equality includes the app launch, window and
// geometry. The caller supplies observations, never viewer claims.
struct ForegroundTurn<Window: Equatable, Actor: Equatable> {
    enum Block: CaseIterable {
        case secureInput, password, permissionPrompt, overlay, unknownControl
        case missingEvidence, unshared, changedSpace, localClick, lostFocus, timeout
        case locked, asleep, switchedUser, permissionLost, disconnect, stop
    }

    enum Evidence: Equatable {
        case front(Window)
        case attached(parent: Window, surface: Window)
        case blocked(Block)
    }

    // Identity, not a wire sequence. A late activation callback must never
    // complete a subsequent click even at the same point in the same app.
    final class Click {
        let window: Window
        let actor: Actor
        fileprivate init(_ window: Window, _ actor: Actor) {
            self.window = window
            self.actor = actor
        }
    }

    private(set) var enabled = false
    private(set) var pending: Click?
    private(set) var active: Click?
    private(set) var warned = false

    mutating func setLocally(_ on: Bool) {
        interrupt(.stop)
        enabled = on
        warned = false
    }

    mutating func interrupt(_ reason: Block) {
        pending = nil
        active = nil
        switch reason {
        case .locked, .asleep, .switchedUser, .permissionLost, .disconnect, .stop: enabled = false
        default: break
        }
    }

    // Only a fresh primary click may request focus. Never retain typed text.
    mutating func begin(_ window: Window, by actor: Actor) -> Click? {
        guard enabled, pending == nil else { return nil }
        active = nil
        let click = Click(window, actor)
        pending = click
        return click
    }

    private mutating func verified(_ evidence: Evidence, for window: Window) -> Bool {
        switch evidence {
        case .blocked(let reason): interrupt(reason)
        case .attached: interrupt(.overlay)
        case .front(let actual):
            if window == actual { return true }
            interrupt(.lostFocus)
        }
        return false
    }

    // Consume the original click exactly once, after independent verification.
    mutating func confirm(_ click: Click, _ evidence: Evidence) -> Bool {
        guard enabled, pending === click else { return false }
        pending = nil
        guard verified(evidence, for: click.window) else { return false }
        active = click
        warned = false
        return true
    }

    mutating func accepts(_ window: Window, by actor: Actor, _ evidence: Evidence) -> Bool {
        guard enabled else { return false }
        if case .blocked(let reason) = evidence { interrupt(reason); return false }
        guard let active else { return false }
        // A verified same-launch popup suspends its parent's keyboard
        // focus. It never acquires a new turn independently.
        if case let .attached(parent, surface) = evidence {
            guard parent == active.window else { interrupt(.overlay); return false }
            return active.actor == actor && surface == window && surface != parent
        }
        guard verified(evidence, for: active.window) else { return false }
        return active.actor == actor && active.window == window
    }

    mutating func needsNotice() -> Bool {
        guard enabled, !warned else { return false }
        warned = true
        return true
    }
}
