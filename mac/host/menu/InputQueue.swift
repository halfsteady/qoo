import Foundation
import CoreGraphics

// One viewer connection. All admission, ownership and RESULT accounting
// stay on the main actor. The driver only receives an immutable request.
@MainActor final class InputQueue {
    private struct Work {
        let request: DocumentRequest
        let sequences: [UInt32]
        var id: UInt32 { request.target.id }
        var keyboard: Bool { if case .key = request.action { return true }; return false }
    }
    private struct Down {
        let window: InputWindow
        let n: UInt32
        let start: CGPoint
        let time: TimeInterval
        var moved = false
        func far(_ p: CGPoint) -> Bool { abs(p.x - start.x) > 3 || abs(p.y - start.y) > 3 }
    }
    private let driver: any DocumentDriver
    private let now: () -> TimeInterval
    private let target: (UInt32) -> InputWindow?
    private let reply: (UInt32, UInt32, InputOutcome) -> Void
    private let caret: (InputWindow, CGRect?) -> Void
    private var displayed: InputWindow?
    private var pending = [Work]()
    private var active: Work?
    private var task: Task<Void, Never>?
    private var down: Down?
    private var turn: ActorID?
    private var lastActivity: TimeInterval = 0
    private var focus: (actor: ActorID, id: UInt32)?
    private var anchor: (id: UInt32, value: SelectionAnchor)?
    private var keys = Set<UInt16>()

    init(driver: any DocumentDriver, now: @escaping () -> TimeInterval,
         target: @escaping (UInt32) -> InputWindow?,
         caret: @escaping (InputWindow, CGRect?) -> Void,
         reply: @escaping (UInt32, UInt32, InputOutcome) -> Void) {
        self.driver = driver
        self.now = now
        self.target = target
        self.caret = caret
        self.reply = reply
    }

    func clearCaret(_ id: UInt32? = nil) {
        guard let window = displayed, id == nil || id == window.id else { return }
        displayed = nil
        caret(window, nil)
    }

    private func showCaret(_ box: CGRect?, in window: InputWindow) {
        guard let box, focus?.id == window.id, focus?.actor == turn, target(window.id) == window,
              box.minX.isFinite, box.minY.isFinite, box.maxY.isFinite,
              box.minX >= 0, box.minX <= window.size.width, box.minY >= 0,
              box.maxY <= window.size.height, box.height > 0 else {
            clearCaret()
            return
        }
        if displayed != window { clearCaret() }
        displayed = window
        caret(window, box)
    }

    private func finish(_ job: Work, _ result: InputOutcome) {
        for n in job.sequences { reply(job.id, n, result) }
    }

    private func cancelPress() {
        guard let held = down else { return }
        down = nil
        reply(held.window.id, held.n, .dropped)
    }

    func cancel(_ id: UInt32? = nil, keyboardOnly: Bool = false) {
        func matches(_ work: Work) -> Bool {
            (id == nil || work.id == id) && (!keyboardOnly || work.keyboard)
        }
        clearCaret(id)
        if !keyboardOnly && (id == nil || down?.window.id == id) { cancelPress() }
        if id == nil || focus?.id == id { focus = nil; keys.removeAll() }
        if id == nil || anchor?.id == id { anchor = nil }
        if id == nil { turn = nil }
        if let job = active, matches(job) {
            task?.cancel()
            active = nil
            finish(job, .dropped)
        }
        let drops = pending.filter(matches)
        pending.removeAll(where: matches)
        for job in drops { finish(job, .dropped) }
    }

    func tick() {
        if let held = down, now() - held.time >= 5 { cancelPress() }
        if let work = active, .now >= work.request.deadline { cancel(work.id) }
    }

    // Priority is scheduling only. It never grants access to an app.
    private func claim(_ actor: ActorID) -> Bool {
        if let old = turn, old != actor {
            if old.who == 1 && actor.who != 1 &&
                (down != nil || active != nil || !pending.isEmpty || now() - lastActivity < 0.5) { return false }
            let nextFocus = focus
            cancel()
            if nextFocus?.actor == actor { focus = nextFocus }
        }
        turn = actor
        lastActivity = now()
        return true
    }

    private func queue(_ window: InputWindow, _ sequences: [UInt32], _ action: DocumentAction) {
        let work = Work(request: DocumentRequest(target: window, action: action, deadline: .now + .seconds(1)),
                        sequences: sequences)
        guard pending.count < 64 else { cancel(); finish(work, .dropped); return }
        pending.append(work)
        drain()
    }

    private func drain() {
        guard task == nil else { return }
        while !pending.isEmpty {
            let work = pending.removeFirst()
            guard .now < work.request.deadline, target(work.id) == work.request.target else {
                finish(work, .dropped)
                continue
            }
            active = work
            let saved = anchor?.id == work.id ? anchor?.value : nil
            task = Task { [weak self, driver] in
                var result = InputOutcome.passed
                var next: DocumentResult?
                do {
                    try Task.checkCancellation()
                    next = try await driver.perform(work.request, anchor: saved)
                } catch let error as InputOutcome { result = error }
                catch { result = .dropped }
                guard let self else { return }
                self.task = nil
                if !Task.isCancelled {
                    self.active = nil
                    self.anchor = next?.anchor.map { (work.id, $0) }
                    self.showCaret(next?.caret, in: work.request.target)
                    self.finish(work, result)
                    // An unsuccessful click must not redirect queued text to
                    // the old selection. Require renewed viewer focus.
                    if case .click = work.request.action, result != .passed {
                        self.cancel(work.id, keyboardOnly: true)
                    }
                }
                self.drain()
            }
            return
        }
    }

    func receive(_ id: UInt32, _ message: Viewer) {
        tick()
        func answer(_ n: UInt32, _ status: InputOutcome) { reply(id, n, status) }
        switch message {
        case let .focus(actor, on):
            if on {
                guard target(id) != nil else { return }
                if let old = focus, old.actor != actor || old.id != id {
                    if old.actor.who == 1 && actor.who != 1 &&
                        (down != nil || active != nil || !pending.isEmpty || now() - lastActivity < 0.5) { return }
                    cancel(old.id, keyboardOnly: true)
                }
                focus = (actor, id)
            } else if focus?.actor == actor && focus?.id == id {
                cancel(id, keyboardOnly: true)
            }
        case let .leave(actor):
            if turn == actor && down?.window.id == id { cancelPress() }
        case let .motion(actor, p):
            guard turn == actor, let held = down, held.window.id == id else { return }
            guard held.window.geometry == p.geometry else { return cancelPress() }
            if held.far(p.location) { down?.moved = true }
        case let .key(actor, n, code, letter, pressed, _, modifiers, text):
            guard let window = target(id) else { return answer(n, .unsupported) }
            guard focus?.actor == actor, focus?.id == id else { return answer(n, .denied) }
            if !pressed {
                // Text edits are atomic. No second OS action on release.
                return answer(n, keys.remove(code) != nil ? .passed : .unsupported)
            }
            guard let key = TextKey(code, letter: letter, held: modifiers, text: text) else {
                return answer(n, .unsupported)
            }
            guard claim(actor) else { return answer(n, .denied) }
            guard down == nil else { return answer(n, .dropped) }
            keys.insert(code)
            queue(window, [n], .key(key))
        case let .button(actor, n, p, button, pressed):
            guard button == 0 else { return answer(n, .unsupported) }
            if pressed {
                guard let window = target(id) else { return answer(n, .unsupported) }
                guard window.geometry == p.geometry else { return answer(n, .stale) }
                guard p.inside(window) else { return answer(n, .unsupported) }
                guard claim(actor) else { return answer(n, .denied) }
                cancelPress()
                down = Down(window: window, n: n, start: p.location, time: now())
            } else {
                guard turn == actor, let held = down else { return answer(n, .denied) }
                guard held.window.id == id, held.window == target(id), p.geometry == held.window.geometry,
                      p.inside(held.window) else { cancelPress(); return answer(n, .dropped) }
                down = nil
                if held.moved && !held.far(p.location) { answer(held.n, .dropped); return answer(n, .dropped) }
                queue(held.window, [held.n, n], .click(held.start, p.location))
            }
        case let .scroll(actor, n, p, dx, dy, _, _):
            guard let window = target(id), dx == 0, p.inside(window) else { return answer(n, .unsupported) }
            guard p.geometry == window.geometry else { return answer(n, .stale) }
            guard dy != 0 else { return answer(n, .passed) }
            guard claim(actor) else { return answer(n, .denied) }
            queue(window, [n], .scroll(p.location, Double(dy)))
        default: break
        }
    }
}

private extension Location {
    var location: CGPoint { CGPoint(x: CGFloat(x), y: CGFloat(y)) }
    func inside(_ window: InputWindow) -> Bool { CGRect(origin: .zero, size: window.size).contains(location) }
}
