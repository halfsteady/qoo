// A decision model only. No process handles, AX objects or event posting.
// Tests supply a snapshot at the instant each ordered message is decided.
struct FixtureDecisions {
    enum Kind { case text, button, scrollbar, unsupported }
    enum Request: Equatable {
        case insert(String), press, caret(Int), select(Int, Int), scroll(Float)
    }
    struct Evidence {
        let window: UInt32
        var element: Int
        var kind: Kind
        var geometry: UInt32 = 1
        var verified = true
        var focusedWindow: UInt32?
        var focusedElementWindow: UInt32?
        var focusedElement: Int?
        var writable = true
        var position: Int?
        var scrollMeasured = false
        var offsetMoved = false
        var confirmed = true
    }
    private struct Down {
        let sequence: UInt32
        let point: Location
        let target: Evidence
        var moved = false
    }
    private var down: Down?
    private var actor: ActorID?
    private var focus: UInt32?
    private var inserted = Set<UInt16>()
    private(set) var requests: [Request] = []
    private(set) var results: [(UInt32, Host)] = []

    mutating func turn(_ next: ActorID?) {
        cancel()
        inserted.removeAll()
        focus = nil
        actor = next
    }

    private mutating func answer(_ id: UInt32, _ n: UInt32, _ outcome: InputOrder.Outcome) {
        results.append((id, .result(n, outcome.rawValue)))
    }

    private mutating func cancel() {
        guard let pending = down else { return }
        down = nil
        answer(pending.target.window, pending.sequence, .dropped)
    }

    private func moved(_ point: Location, since start: Location) -> Bool {
        // Provisional three-point tolerance, including excursions before up.
        abs(point.x - start.x) > 3 || abs(point.y - start.y) > 3
    }

    private mutating func attempt(_ request: Request, _ target: Evidence) -> InputOrder.Outcome {
        requests.append(request)
        // A timeout is an uncertain result. Never try another route.
        return target.confirmed ? .passed : .unsupported
    }

    mutating func decide(_ id: UInt32, _ message: Viewer, _ target: Evidence) {
        let safe = target.verified && target.window == id
        switch message {
        case .focus(let who, let on) where actor == who:
            if on || focus == id {
                inserted.removeAll()
                focus = on && safe ? id : nil
            }
        case .leave(let who) where actor == who && down?.target.window == id:
            cancel()
        case .motion(let who, let point) where actor == who && down?.target.window == id:
            guard let start = down else { return }
            guard safe, start.target.element == target.element, point.geometry == target.geometry,
                  start.point.geometry == target.geometry else { return cancel() }
            if moved(point, since: start.point) { down?.moved = true }
        case let .key(who, n, code, _, pressed, _, _, text):
            guard actor == who, focus == id else { return answer(id, n, .noTurn) }
            if !pressed {
                return answer(id, n, inserted.remove(code) == nil ? .unsupported : .passed)
            }
            // Do not type into the old field while a click is undecided.
            guard down == nil else { return answer(id, n, .dropped) }
            guard !text.isEmpty, target.kind == .text, target.writable else { return answer(id, n, .unsupported) }
            guard safe, target.focusedWindow == id, target.focusedElementWindow == id,
                  target.focusedElement == target.element else { return answer(id, n, .noTurn) }
            let outcome = attempt(.insert(text), target)
            if outcome == .passed { inserted.insert(code) }
            answer(id, n, outcome)
        case let .scroll(who, n, point, dx, dy, _, end):
            guard actor == who else { return answer(id, n, .noTurn) }
            guard point.geometry == target.geometry else { return answer(id, n, .stale) }
            guard safe, target.kind == .scrollbar, target.scrollMeasured, target.writable,
                  dx == 0, dy != 0, !end else { return answer(id, n, .unsupported) }
            let outcome = attempt(.scroll(dy), target)
            answer(id, n, target.offsetMoved ? outcome : .unsupported)
        case let .button(who, n, point, button, pressed):
            guard actor == who else { return answer(id, n, .noTurn) }
            guard button == 0 else { return answer(id, n, .unsupported) }
            if pressed {
                cancel()
                guard point.geometry == target.geometry else { return answer(id, n, .stale) }
                guard safe, target.writable, target.kind == .text || target.kind == .button
                else { return answer(id, n, .unsupported) }
                down = Down(sequence: n, point: point, target: target)
                return
            }
            guard let start = down else { return answer(id, n, .unsupported) }
            guard start.target.window == id else {
                cancel()
                return answer(id, n, .dropped)
            }
            down = nil
            let outcome: InputOrder.Outcome
            if !safe || start.target.element != target.element || start.target.kind != target.kind ||
                point.geometry != target.geometry || start.point.geometry != target.geometry {
                outcome = .dropped
            } else if !target.writable {
                outcome = .unsupported
            } else if start.moved || moved(point, since: start.point) {
                if target.kind == .text, let a = start.target.position, let b = target.position, a >= 0, b >= 0 {
                    outcome = attempt(.select(min(a, b), max(a, b)), target)
                } else { outcome = .unsupported }
            } else if target.kind == .button {
                outcome = attempt(.press, target)
            } else if let position = target.position, position >= 0 {
                outcome = attempt(.caret(position), target)
            } else { outcome = .unsupported }
            answer(id, start.sequence, outcome)
            answer(id, n, outcome)
        default: break
        }
    }
}
