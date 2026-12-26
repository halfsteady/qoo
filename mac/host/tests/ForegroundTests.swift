// Model only. No OS event sources, event posting, timers, windows or network.
// The only caller is the table of artificial transitions below.
private struct ForegroundTrial {
    struct Target: Equatable {
        let app, launch, window: Int
    }
    enum Block: CaseIterable {
        case sleep, locked, login, switchedUser, secureInput, password, permissionPrompt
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

    var indicator: String? {
        switch state {
        case .off: return nil
        case .waiting, .awaitingFocus: return "Qoo · Waiting for idle"
        case .ready: return "Qoo · In use"
        }
    }

    mutating func chooseLocally(_ selected: Target) {
        guard state == .off else { return }
        target = selected
        state = .waiting
    }

    mutating func stop(_ why: Block) {
        guard state != .off else { return }
        state = .off
        released = held
        held.removeAll()
        target = nil
        actor = nil
        warned = false
        notices.append(why == .localTouch ? "Input stopped because someone is using the Mac." :
                           "Input stopped. Check the Mac before starting again.")
    }

    mutating func observe(idleSeconds: Int, front: Target?, blocked: Block?) {
        guard state != .off else { return }
        if let blocked { return stop(blocked) }
        if state == .waiting {
            guard idleSeconds >= 60 else { return }
            state = .awaitingFocus
            return
        }
        guard idleSeconds >= 60 else { return stop(.localTouch) }
        guard target == front else { return stop(.missingEvidence) }
        state = .ready
    }

    mutating func consider(_ action: Action, by person: Int, in window: Target,
                           front: Target?, blocked: Block? = nil, current: Bool = true) -> Decision {
        guard state == .ready else { return .refused }
        if let blocked { stop(blocked); return .refused }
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
        trial.observe(idleSeconds: 500, front: target, blocked: nil)
        precondition(trial.consider(.scroll, by: 1, in: target, front: target) == .refused)
        trial.chooseLocally(target)
        trial.observe(idleSeconds: 59, front: target, blocked: nil)
        precondition(trial.state == .waiting && trial.indicator != nil)
        trial.observe(idleSeconds: 60, front: nil, blocked: nil)
        precondition(trial.state == .awaitingFocus)
        precondition(trial.consider(.scroll, by: 1, in: target, front: target) == .refused)
        trial.observe(idleSeconds: 61, front: target, blocked: nil)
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
            copy.observe(idleSeconds: 90, front: target, blocked: nil)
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
        trial.observe(idleSeconds: 0, front: target, blocked: nil)
        precondition(trial.indicator == nil && trial.notices.last?.contains("someone is using") == true)
        print("PASS model only, default off, idle, focus confirmation, exclusive holds, stale geometry and local takeover")
        print("PASS model only, \(ForegroundTrial.Block.allCases.count) stop reasons, wrong and relaunched windows, no automatic restart")
    }
}
