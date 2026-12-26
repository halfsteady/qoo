import Foundation
import CoreGraphics

// One viewer connection. All admission, ownership and RESULT accounting
// stay on the main actor. The driver only receives an immutable request.
@MainActor final class InputQueue {
    private struct Work {
        let actor: ActorID
        let window: InputWindow
        var action: DocumentAction
        var sequences: [UInt32]
        var id: UInt32 { window.id }
        var keyboard: Bool { if case .key = action { return true }; return false }

        mutating func join(_ next: Work) -> Bool {
            guard actor == next.actor, window == next.window, sequences.count < 1024 else { return false }
            switch (action, next.action) {
            case let (.key(a), .key(b)):
                guard let merged = TextKey(joining: a, b) else { return false }
                action = .key(merged)
            case let (.scroll(p, a), .scroll(q, b)):
                guard p == q, a.sign == b.sign else { return false }
                action = .scroll(p, a + b)
            default: return false
            }
            sequences += next.sequences
            return true
        }
    }
    private struct Down {
        let window: InputWindow
        let n: UInt32
        let start: CGPoint
        let time: TimeInterval
        var button: UInt8 = 0
        var moved = false
        func far(_ p: CGPoint) -> Bool { abs(p.x - start.x) > 3 || abs(p.y - start.y) > 3 }
    }
    #if QOO_FOREGROUND
    let foreground = ForegroundRoute()

    func interruptForeground(_ reason: WindowTurn.Block) {
        if let down, !InputWindow.eligible(down.window.app) { cancelPress() }
        foreground.interrupt(reason)
    }
    #endif
    private let driver: any DocumentDriver
    private let now: () -> TimeInterval
    private let target: (UInt32) -> InputWindow?
    private let reply: (UInt32, UInt32, InputOutcome) -> Void
    private let caret: (InputWindow, CGRect?) -> Void
    private let notify: (UInt32, TypingNotice) -> Void
    private var warned = [UInt32: Set<TypingNotice>]()
    private var displayed: InputWindow?
    private var pending = [Work]()
    private var active: Work?
    private var started = ContinuousClock.now
    private let history: WindowHistory
    private var task: Task<Void, Never>?
    private var down: Down?
    private var turn: ActorID?
    private var lastActivity: TimeInterval = 0
    private var focus = [ActorID: UInt32]()
    private var anchor: (id: UInt32, value: SelectionAnchor)?

    init(driver: any DocumentDriver, history: WindowHistory, now: @escaping () -> TimeInterval,
         target: @escaping (UInt32) -> InputWindow?,
         notify: @escaping (UInt32, TypingNotice) -> Void = { _, _ in },
         caret: @escaping (InputWindow, CGRect?) -> Void,
         reply: @escaping (UInt32, UInt32, InputOutcome) -> Void) {
        self.driver = driver
        self.history = history
        self.now = now
        self.target = target
        self.notify = notify
        self.caret = caret
        self.reply = reply
    }

    func clearCaret(_ id: UInt32? = nil) {
        guard let window = displayed, id == nil || id == window.id else { return }
        displayed = nil
        caret(window, nil)
    }

    private func showCaret(_ box: CGRect?, in window: InputWindow) {
        guard let box, let turn, focus[turn] == window.id, target(window.id) == window,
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
        #if QOO_FOREGROUND
        foreground.cancelDrag()
        #endif
        reply(held.window.id, held.n, .dropped)
    }

    func gone(_ id: UInt32) {
        warned.removeValue(forKey: id)
        focus = focus.filter { $0.value != id }
        cancel(id)
    }

    func cancel(_ id: UInt32? = nil, keyboardOnly: Bool = false, why: InputReason = .cancelled) {
        func matches(_ work: Work) -> Bool {
            (id == nil || work.id == id) && (!keyboardOnly || work.keyboard)
        }
        #if QOO_FOREGROUND
        foreground.interrupt(.lostFocus, id: id)
        #endif
        clearCaret(id)
        if !keyboardOnly && (id == nil || down?.window.id == id) { cancelPress() }
        if id == nil || anchor?.id == id { anchor = nil }
        if id == nil { turn = nil }
        if let job = active, matches(job) {
            task?.cancel()
            active = nil
            history.input(job.action, since: started, result: .dropped, why: why)
            finish(job, .dropped)
        }
        let drops = pending.filter(matches)
        pending.removeAll(where: matches)
        for job in drops { finish(job, .dropped) }
    }

    func tick() {
        #if QOO_FOREGROUND
        foreground.tick(now())
        #endif
        if let held = down, now() - held.time >= 5 { cancelPress() }
        if let work = active, .now >= started + .seconds(1) { cancel(work.id, why: .timeout) }
    }

    // Priority is scheduling only. It never grants access to an app.
    private func claim(_ actor: ActorID) -> Bool {
        if let old = turn, old != actor {
            if old.who == 1 && actor.who != 1 &&
                (down != nil || active != nil || !pending.isEmpty || now() - lastActivity < 0.5) { return false }
            cancel()
        }
        turn = actor
        lastActivity = now()
        return true
    }

    private func queue(_ window: InputWindow, _ sequences: [UInt32], _ action: DocumentAction) {
        guard let turn else { return }
        let work = Work(actor: turn, window: window, action: action, sequences: sequences)
        if let i = pending.indices.last, pending[i].join(work) { return }
        guard pending.count < 64 else { finish(work, .dropped); return }
        pending.append(work)
        drain()
    }

    private func drain() {
        guard task == nil else { return }
        while !pending.isEmpty {
            let work = pending.removeFirst()
            guard target(work.id) == work.window else {
                finish(work, .dropped)
                continue
            }
            active = work
            started = .now
            let request = DocumentRequest(target: work.window, action: work.action, deadline: started + .seconds(1))
            let saved = anchor?.id == work.id ? anchor?.value : nil
            task = Task { [weak self, driver] in
                var result = InputOutcome.passed
                var why: InputReason?
                var next: DocumentResult?
                do {
                    try Task.checkCancellation()
                    next = try await driver.perform(request, anchor: saved)
                } catch let error as InputReason {
                    result = error.outcome
                    why = error
                } catch let error as InputOutcome { result = error }
                catch { result = .dropped }
                guard let self else { return }
                self.task = nil
                if !Task.isCancelled {
                    self.history.input(work.action, since: self.started, result: result, why: why)
                    if let notice = why?.notice, self.warned[work.id, default: []].insert(notice).inserted {
                        self.notify(work.id, notice)
                    }
                    self.active = nil
                    self.anchor = next?.anchor.map { (work.id, $0) }
                    self.showCaret(next?.caret, in: work.window)
                    self.finish(work, result)
                    // An unsuccessful click must not redirect queued text to
                    // the old selection. Keep viewer focus for later keys.
                    if case .click = work.action, result != .passed {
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
            // Focus belongs to the viewer. It cannot authorize an edit,
            // and moving it cannot retarget previously admitted work.
            let old = focus[actor]
            if on {
                guard old != nil || focus.count < 256 else { return }
                focus[actor] = id
            } else if old == id { focus.removeValue(forKey: actor) }
            if actor == turn, let old, focus[actor] != old {
                clearCaret(old)
                #if QOO_FOREGROUND
                foreground.viewerFocusLeft(old)
                if let down, down.window.id == old, !InputWindow.eligible(down.window.app) { cancelPress() }
                #endif
            }
        case let .leave(actor):
            if turn == actor && down?.window.id == id { cancelPress() }
        case let .motion(actor, p):
            guard turn == actor, let held = down, held.window.id == id else { return }
            guard held.window.geometry == p.geometry else { return cancelPress() }
            if held.far(p.location) { down?.moved = true }
            #if QOO_FOREGROUND
            if !InputWindow.eligible(held.window.app), down?.moved == true {
                guard held.button == 0, target(id) == held.window, p.inside(held.window),
                      foreground.drag(in: held.window, by: actor, from: held.start,
                                      to: p.location, release: false) == .passed else { return cancelPress() }
            }
            #endif
        case let .key(actor, n, code, letter, pressed, repeated, modifiers, text):
            guard let window = target(id) else { return answer(n, .unsupported) }
            #if QOO_FOREGROUND
            if !InputWindow.eligible(window.app), !foreground.person(actor) { return answer(n, .denied) }
            #endif
            if !pressed || (text.isEmpty && (54...63).contains(code)) { return answer(n, .passed) }
            #if QOO_FOREGROUND
            if !InputWindow.eligible(window.app) {
                var result = InputOutcome.denied
                if focus[actor] == id, turn == actor, down == nil {
                    guard let action = ForegroundAction.keyDown(code: code, letter: letter, held: modifiers,
                                                                text: text, repeated: repeated)
                    else { return answer(n, .unsupported) }
                    result = foreground.perform(action, in: window, by: actor)
                }
                if result != .passed && foreground.needsNotice() { notify(id, .clickAgain) }
                return answer(n, result)
            }
            #endif
            guard focus[actor] == id else { return answer(n, .denied) }
            guard let key = TextKey(code, letter: letter, held: modifiers, text: text) else {
                return answer(n, .unsupported)
            }
            guard claim(actor) else { return answer(n, .denied) }
            guard down == nil else { return answer(n, .dropped) }
            queue(window, [n], .key(key))
        case let .button(actor, n, p, button, pressed):
            #if QOO_FOREGROUND
            guard button == 0 || (button == 1 && (pressed ? target(id) : down?.window).map {
                !InputWindow.eligible($0.app)
            } == true) else { return answer(n, .unsupported) }
            #else
            guard button == 0 else { return answer(n, .unsupported) }
            #endif
            if pressed {
                guard let window = target(id) else { return answer(n, .unsupported) }
                guard window.geometry == p.geometry else { return answer(n, .stale) }
                guard p.inside(window) else { return answer(n, .unsupported) }
                #if QOO_FOREGROUND
                if !InputWindow.eligible(window.app), !foreground.person(actor) { return answer(n, .denied) }
                #endif
                guard claim(actor) else { return answer(n, .denied) }
                cancelPress()
                #if QOO_FOREGROUND
                if InputWindow.eligible(window.app) { foreground.interrupt(.lostFocus) }
                else if task != nil { return answer(n, .dropped) }
                #endif
                down = Down(window: window, n: n, start: p.location, time: now(), button: button)
            } else {
                guard turn == actor, let held = down else { return answer(n, .denied) }
                guard held.button == button, held.window.id == id, held.window == target(id), p.geometry == held.window.geometry,
                      p.inside(held.window) else { cancelPress(); return answer(n, .dropped) }
                down = nil
                #if QOO_FOREGROUND
                if !InputWindow.eligible(held.window.app) {
                    if held.moved || held.far(p.location) {
                        let result = button == 0 ? foreground.drag(in: held.window, by: actor,
                            from: held.start, to: p.location, release: true) : .unsupported
                        answer(held.n, result)
                        return answer(n, result)
                    }
                    foreground.click(held.window, at: held.start, button: button, pressed: held.time,
                                     by: actor, now: now, current: target) {
                        [reply, notify] outcome in
                        if outcome == .dropped { notify(id, .clickMissed) }
                        reply(id, held.n, outcome)
                        reply(id, n, outcome)
                    }
                    return
                }
                #endif
                if held.moved && !held.far(p.location) { answer(held.n, .dropped); return answer(n, .dropped) }
                queue(held.window, [held.n, n], .click(held.start, p.location))
            }
        case let .scroll(actor, n, p, dx, dy, finger, end):
            guard let window = target(id), p.inside(window) else { return answer(n, .unsupported) }
            guard p.geometry == window.geometry else { return answer(n, .stale) }
            #if QOO_FOREGROUND
            if !InputWindow.eligible(window.app) {
                guard turn == actor, down == nil else { return answer(n, .denied) }
                return answer(n, foreground.perform(.scroll(p.location, dx: dx, dy: dy, finger: finger, end: end),
                                                    in: window, by: actor))
            }
            #endif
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
