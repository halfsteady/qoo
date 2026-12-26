// Only invented windows and events. No imports, AppKit or driver.
@main struct ForegroundChecks {
    struct Target: Equatable {
        let app, launch, window, geometry: Int
    }
    typealias Turn = ForegroundTurn<Target, Int>

    static func main() {
        let a = Target(app: 1, launch: 1, window: 1, geometry: 1)
        let b = Target(app: 2, launch: 2, window: 2, geometry: 1)
        let menu = Target(app: 1, launch: 1, window: 3, geometry: 1)
        let sibling = Target(app: 1, launch: 1, window: 4, geometry: 1)
        let relaunched = Target(app: 1, launch: 3, window: 1, geometry: 1)
        let resized = Target(app: 1, launch: 1, window: 1, geometry: 2)
        var turn = Turn()
        precondition(turn.begin(a, by: 1) == nil)
        turn.setLocally(true)
        precondition(!turn.accepts(a, by: 1, .front(a)))
        let first = turn.begin(a, by: 1)!
        precondition(!turn.accepts(a, by: 1, .front(a)))
        precondition(turn.confirm(first, .front(a)))
        precondition(!turn.confirm(first, .front(a)))
        precondition(turn.accepts(a, by: 1, .front(a)))
        precondition(!turn.accepts(a, by: 2, .front(a)))

        let popup = Turn.Evidence.attached(parent: a, surface: menu)
        precondition(!turn.accepts(a, by: 1, popup))
        precondition(turn.accepts(menu, by: 1, popup))
        precondition(turn.accepts(a, by: 1, .front(a)))
        var unrelated = turn
        precondition(!unrelated.accepts(menu, by: 1, .attached(parent: sibling, surface: menu)))
        precondition(unrelated.active == nil)

        for wrong in [sibling, relaunched, resized, b] {
            var copy = turn
            precondition(!copy.accepts(a, by: 1, .front(wrong)))
            precondition(!copy.accepts(a, by: 1, .front(a)))
            let ticket = copy.begin(a, by: 1)!
            precondition(!copy.confirm(ticket, .front(wrong)))
        }
        for reason in Turn.Block.allCases {
            var copy = turn
            precondition(!copy.accepts(a, by: 1, .blocked(reason)))
            precondition(!copy.accepts(a, by: 1, .front(a)))
            copy.setLocally(true)
            let pending = copy.begin(b, by: 1)!
            copy.interrupt(reason)
            precondition(!copy.confirm(pending, .front(b)))
            precondition(copy.active == nil && copy.pending == nil)
            switch reason {
            case .locked, .asleep, .switchedUser, .permissionLost, .disconnect, .stop:
                precondition(!copy.enabled)
            default: precondition(copy.enabled)
            }
        }
        turn.interrupt(.localClick)
        precondition(!turn.accepts(a, by: 1, .front(a)))
        let second = turn.begin(b, by: 1)!
        precondition(turn.confirm(second, .front(b)))
        precondition(turn.accepts(b, by: 1, .front(b)))
        turn.setLocally(false)
        precondition(!turn.accepts(b, by: 1, .front(b)))
        print("PASS click-to-focus model, verified popup, stale callbacks, \(Turn.Block.allCases.count) interruptions")
    }
}
