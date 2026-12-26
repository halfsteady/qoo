import Foundation

// Build-only boundary. The sole implementation is a test double.
typealias WindowTurn = ForegroundTurn<InputWindow, ActorID>

enum ForegroundAction {
    enum Selection { case press, move, release }
    enum Shortcut { case find, location }
    case shortcut(Shortcut)
    case key(TextKey)
    case click(CGPoint, button: UInt8, count: Int)
    case selection(Selection, CGPoint)
    case scroll(CGPoint, dx: Float, dy: Float, finger: Bool, end: Bool)

    // Model semantic shortcuts separately from text. Never replay a
    // modifier or infer a command from a physical key on a different layout.
    static func keyDown(code: UInt16, letter: UInt32, held: UInt8, text: String,
                        repeated: Bool) -> Self? {
        if text.isEmpty && held & ~UInt8(16) == 8 {
            guard !repeated else { return nil }
            switch letter {
            case 102: return .shortcut(.find)
            case 108: return .shortcut(.location)
            default: break
            }
        }
        guard let key = TextKey(code, letter: letter, held: held, text: text) else { return nil }
        return .key(key)
    }
}

@MainActor protocol ForegroundPort: AnyObject {
    var doubleClickInterval: TimeInterval { get }
    func permits(_ app: SharedApp) -> Bool
    func identifiesPerson(_ actor: ActorID) -> Bool
    func requestFront(_ window: InputWindow, at point: CGPoint, ready: @escaping @MainActor () -> Void)
    func check(_ window: InputWindow, action: ForegroundAction) -> WindowTurn.Evidence
    func apply(_ action: ForegroundAction, in window: InputWindow) -> Bool
    // Abandon only this selection. Never release into a new window.
    func cancelSelection(in window: InputWindow)
}

@MainActor final class ForegroundRoute {
    private struct Tap {
        let point: CGPoint
        let time: TimeInterval
        let done: (InputOutcome) -> Void

        func followed(by other: Tap, within interval: TimeInterval) -> Bool {
            other.time >= time && other.time - time <= interval &&
            abs(point.x - other.point.x) <= 3 && abs(point.y - other.point.y) <= 3
        }
    }

    private var turn = WindowTurn()
    private var port: (any ForegroundPort)?
    private var deadline: TimeInterval = 0
    private var first, second, previous: Tap?
    private var pendingButton: UInt8 = 0
    private var selecting: InputWindow?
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

    func cancelDrag() {
        if let selecting {
            self.selecting = nil
            port?.cancelSelection(in: selecting)
        }
    }

    func interrupt(_ reason: WindowTurn.Block, id: UInt32? = nil) {
        if let id, turn.pending?.window.id != id && turn.active?.window.id != id { return }
        cancelDrag()
        turn.interrupt(reason)
        if !enabled { port = nil }
        previous = nil
        let dropped = [first, second]
        first = nil
        second = nil
        for tap in dropped { tap?.done(.dropped) }
    }

    func viewerFocusLeft(_ id: UInt32) {
        // A viewer focus change can be the parent's attached menu.
        // Cancel unfinished clicks. Require fresh evidence for the next action.
        previous = nil
        if turn.pending?.window.id == id { interrupt(.lostFocus) }
    }

    func tick(_ now: TimeInterval) {
        if turn.pending != nil, now >= deadline { interrupt(.timeout) }
    }

    func needsNotice() -> Bool { turn.needsNotice() }

    func click(_ window: InputWindow, at point: CGPoint, button: UInt8, pressed: TimeInterval,
               by actor: ActorID, now: @escaping () -> TimeInterval, current: @escaping (UInt32) -> InputWindow?,
               done: @escaping (InputOutcome) -> Void) {
        guard let port, person(actor), permits(window.app) else { return done(.denied) }
        let tap = Tap(point: point, time: pressed, done: done)
        if window.popupParent != nil {
            previous = nil
            return done(perform(.click(point, button: button, count: 1), in: window, by: actor))
        }
        if let pending = turn.pending {
            // A fast second tap can arrive while activation is still outstanding.
            if pending.actor == actor, pending.window == window, pendingButton == 0,
               button == 0, second == nil, first?.followed(by: tap, within: port.doubleClickInterval) == true {
                second = tap
                return
            }
            interrupt(.lostFocus)
        }
        if turn.active?.actor == actor, turn.active?.window == window {
            return applyTap(tap, button: button, in: window, by: actor)
        }
        previous = nil
        guard let token = turn.begin(window, by: actor) else { return done(.denied) }
        deadline = now() + 0.300
        first = tap
        pendingButton = button
        port.requestFront(window, at: point) { [weak self, weak port] in
            guard let self, let port, self.turn.pending === token else { return }
            let evidence = port.check(window, action: .click(point, button: button, count: 1))
            guard self.turn.pending === token else { return }
            guard current(window.id) == window, self.person(actor), now() < self.deadline,
                  self.turn.confirm(token, evidence) else { return self.interrupt(.missingEvidence) }
            self.first = nil
            self.applyTap(tap, button: button, in: window, by: actor)
            if let next = self.second {
                self.second = nil
                guard current(window.id) == window, now() < self.deadline else { return next.done(.dropped) }
                self.applyTap(next, button: 0, in: window, by: actor)
            }
        }
    }

    private func applyTap(_ tap: Tap, button: UInt8, in window: InputWindow, by actor: ActorID) {
        let twice = button == 0 && previous?.followed(by: tap, within: port?.doubleClickInterval ?? 0) == true
        let result = perform(.click(tap.point, button: button, count: twice ? 2 : 1), in: window, by: actor)
        previous = result == .passed && button == 0 && !twice ? tap : nil
        tap.done(result)
    }

    // Keys, scrolls and selections never request activation.
    func perform(_ action: ForegroundAction, in window: InputWindow, by actor: ActorID) -> InputOutcome {
        guard let port, person(actor), permits(window.app), let active = turn.active,
              active.actor == actor else { return .denied }
        previous = nil
        let evidence = port.check(window, action: action)
        if case let .attached(parent, surface) = evidence {
            guard surface.popupParent == parent.id, parent.owner == surface.owner,
                  parent.app == surface.app, parent.popupParent == nil else {
                interrupt(.overlay)
                return .denied
            }
        }
        guard turn.accepts(window, by: actor, evidence) else {
            cancelDrag()
            return .denied
        }
        guard port.apply(action, in: window) else { interrupt(.lostFocus); return .dropped }
        return .passed
    }

    func drag(in window: InputWindow, by actor: ActorID, from start: CGPoint,
              to point: CGPoint, release: Bool) -> InputOutcome {
        guard window.popupParent == nil else { return .unsupported }
        if selecting == nil {
            let result = perform(.selection(.press, start), in: window, by: actor)
            guard result == .passed else { return result }
            selecting = window
        }
        guard selecting == window else { cancelDrag(); return .dropped }
        let result = perform(.selection(release ? .release : .move, point), in: window, by: actor)
        if result != .passed { cancelDrag() }
        if release { selecting = nil }
        return result
    }
}
