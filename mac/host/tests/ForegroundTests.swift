// Model only. No OS event sources, event posting, timers, windows or network.
// The only caller is the table of artificial transitions below.
private struct ForegroundTrial {
    struct Target: Equatable {
        let app, launch, window: Int
    }
    enum Block: CaseIterable {
        case sleep, locked, login, switchedUser, secureInput, password, permissionPrompt
        case displayOff, monitoringLost, ambiguousInput, staleEvidence, focusTimeout, spaceChanged
        case overlay, missingEvidence, noPermission, unshared, disconnected, stop, localTouch
    }
    enum State: Equatable { case off, waiting, awaitingFocus, ready }
    enum Decision: Equatable { case refused, stale, busy, simulated }
    enum Hold: Hashable { case key(Int), button(Int) }
    enum Action { case press(Hold), release(Hold), scroll }
    private(set) var state = State.off
    private(set) var target: Target?
    private(set) var actor: Int?
    private(set) var held = Set<Hold>()
    private(set) var released = Set<Hold>()
    private(set) var notices = [String]()
    private var warned = false
    private var restoreFocus = false
    private var previous: Target?

    var indicator: String? {
        switch state {
        case .off: return nil
        case .waiting: return "Qoo · Waiting for idle"
        case .awaitingFocus: return "Qoo · Checking window"
        case .ready: return "Qoo · In use"
        }
    }

    mutating func chooseLocally(_ selected: Target, restoreFocus: Bool = false) {
        guard state == .off else { return }
        self.restoreFocus = restoreFocus
        released.removeAll()
        target = selected
        state = .waiting
    }

    mutating func stop(_ why: Block) {
        guard state != .off else { return }
        clearTurn()
        notices.append(why == .localTouch ? "Input stopped because someone is using the Mac." :
                           "Input stopped. Check the Mac before starting again.")
    }

    private mutating func clearTurn() {
        previous = nil
        restoreFocus = false
        state = .off
        released = held
        held.removeAll()
        target = nil
        actor = nil
        warned = false
    }

    // A candidate for review only. Local takeover, uncertainty and Stop
    // bypass this path. No delayed restoration after the turn ends.
    mutating func finish(front: Target?, stillEligible: Target?, blocked: Block?) -> Target? {
        guard state != .off else { return nil }
        if let blocked { stop(blocked); return nil }
        defer { clearTurn() }
        guard state == .ready, front == target, held.isEmpty,
              let previous, previous != target, stillEligible == previous else { return nil }
        return previous
    }

    // Count only quiet time observed continuously since local consent.
    // A request before the threshold isn't saved for later.
    mutating func observe(quietSeconds: Int, front: Target?, blocked: Block?, request: Bool = false) {
        guard state != .off else { return }
        if let blocked { return stop(blocked) }
        if state == .waiting {
            guard request, quietSeconds >= 60 else { return }
            guard let front else { return stop(.missingEvidence) }
            if restoreFocus { previous = front }
            state = .awaitingFocus
            return
        }
        guard quietSeconds >= 60 else { return stop(.localTouch) }
        guard target == front else { return stop(.missingEvidence) }
        state = .ready
    }

    mutating func consider(_ action: Action, by person: Int, in window: Target,
                           front: Target?, blocked: Block? = nil, current: Bool = true) -> Decision {
        if let blocked { stop(blocked); return .refused }
        guard state == .ready else { return .refused }
        guard front == target else { stop(.missingEvidence); return .refused }
        guard window == target else { return .refused }
        if let actor, actor != person {
            if !warned { notices.append("Someone else is using this window.") }
            warned = true
            return .busy
        }
        switch action {
        case .release(let hold):
            guard held.remove(hold) != nil else { return .refused }
            if held.isEmpty { actor = nil; warned = false }
        case .press(let hold):
            guard current else { return .stale }
            guard held.insert(hold).inserted else { return .refused }
            actor = person
        case .scroll:
            guard current else { return .stale }
        }
        return .simulated
    }
}

@main struct ForegroundChecks {
    static func main() {
        let target = ForegroundTrial.Target(app: 1, launch: 1, window: 2)
        let other = ForegroundTrial.Target(app: 1, launch: 1, window: 3)
        let relaunched = ForegroundTrial.Target(app: 1, launch: 2, window: 2)
        var trial = ForegroundTrial()
        precondition(trial.indicator == nil)
        trial.observe(quietSeconds: 500, front: target, blocked: nil)
        precondition(trial.consider(.scroll, by: 1, in: target, front: target) == .refused)
        trial.chooseLocally(target)
        trial.observe(quietSeconds: 59, front: target, blocked: nil, request: true)
        precondition(trial.state == .waiting && trial.indicator != nil)
        trial.observe(quietSeconds: 60, front: nil, blocked: nil)
        precondition(trial.state == .waiting)
        trial.observe(quietSeconds: 60, front: other, blocked: nil, request: true)
        precondition(trial.state == .awaitingFocus && trial.indicator == "Qoo · Checking window")
        precondition(trial.consider(.scroll, by: 1, in: target, front: target) == .refused)
        trial.observe(quietSeconds: 61, front: target, blocked: nil)
        precondition(trial.state == .ready && trial.indicator == "Qoo · In use")
        precondition(trial.consider(.scroll, by: 1, in: target, front: target, current: false) == .stale)
        precondition(trial.consider(.scroll, by: 1, in: other, front: target) == .refused)
        precondition(trial.consider(.press(.button(1)), by: 1, in: target, front: target) == .simulated)
        precondition(trial.consider(.press(.key(2)), by: 1, in: target, front: target) == .simulated)
        for _ in 0..<2 {
            precondition(trial.consider(.scroll, by: 2, in: target, front: target) == .busy)
        }
        precondition(trial.notices.count == 1)
        for block in ForegroundTrial.Block.allCases {
            var copy = trial
            precondition(copy.consider(.scroll, by: 1, in: target, front: target, blocked: block) == .refused)
            precondition(copy.state == .off && copy.actor == nil && copy.held.isEmpty && copy.target == nil)
            precondition(copy.released == [.button(1), .key(2)] && copy.indicator == nil)
            copy.observe(quietSeconds: 90, front: target, blocked: nil)
            precondition(copy.state == .off)
        }
        for wrong in [nil, other, relaunched] {
            var copy = trial
            precondition(copy.consider(.scroll, by: 1, in: target, front: wrong) == .refused)
            precondition(copy.state == .off)
        }
        precondition(trial.consider(.release(.key(2)), by: 1, in: target, front: target) == .simulated)
        precondition(trial.actor == 1)
        precondition(trial.consider(.release(.button(1)), by: 1, in: target, front: target, current: false) == .simulated)
        precondition(trial.consider(.scroll, by: 2, in: target, front: target) == .simulated)
        var noRestore = trial
        precondition(noRestore.finish(front: target, stillEligible: other, blocked: nil) == nil)
        trial.observe(quietSeconds: 0, front: target, blocked: nil)
        precondition(trial.indicator == nil && trial.notices.last?.contains("someone is using") == true)
        // A returning local user wins in every phase, including the
        // interval between a focus request and its confirmation.
        var turn = ForegroundTrial()
        turn.chooseLocally(target, restoreFocus: true)
        let waiting = turn
        turn.observe(quietSeconds: 60, front: other, blocked: nil, request: true)
        let checking = turn
        turn.observe(quietSeconds: 61, front: target, blocked: nil)
        var unknown = waiting
        unknown.observe(quietSeconds: 60, front: nil, blocked: nil, request: true)
        precondition(unknown.state == .off)
        for block in ForegroundTrial.Block.allCases {
            for var copy in [waiting, checking, turn] {
                copy.observe(quietSeconds: 61, front: target, blocked: block, request: true)
                precondition(copy.state == .off && copy.indicator == nil)
                copy.observe(quietSeconds: 120, front: target, blocked: nil, request: true)
                precondition(copy.consider(.scroll, by: 1, in: target, front: target) == .refused)
                precondition(copy.finish(front: target, stillEligible: other, blocked: nil) == nil)
            }
            var copy = turn
            precondition(copy.finish(front: target, stillEligible: other, blocked: block) == nil)
            precondition(copy.state == .off)
        }
        let replaced = ForegroundTrial.Target(app: 1, launch: 2, window: 3)
        for invalid in [nil, target, replaced] {
            var copy = turn
            precondition(copy.finish(front: target, stillEligible: invalid, blocked: nil) == nil)
        }
        var moved = turn
        precondition(moved.finish(front: other, stillEligible: other, blocked: nil) == nil)
        var dragging = turn
        precondition(dragging.consider(.press(.button(1)), by: 1, in: target, front: target) == .simulated)
        precondition(dragging.finish(front: target, stillEligible: other, blocked: nil) == nil)
        precondition(turn.finish(front: target, stillEligible: other, blocked: nil) == other)
        precondition(turn.finish(front: target, stillEligible: other, blocked: nil) == nil)
        print("PASS model only, fresh request after quiet interval, local takeover in every phase")
        print("PASS model only, previous focus candidate once on clean, opted-in finish only")
        print("PASS model only, default off, idle, focus confirmation, exclusive holds, stale geometry and local takeover")
        print("PASS model only, \(ForegroundTrial.Block.allCases.count) stop reasons, wrong and relaunched windows, no automatic restart")
    }
}
