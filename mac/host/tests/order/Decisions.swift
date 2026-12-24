// A decision model only. No process handles, AX objects or event posting.
// Tests supply a snapshot at the instant each ordered message is decided.
struct FixtureDecisions {
    enum Kind { case text, button, scrollbar, title, unsupported }

    // A snapshot for a standard TextEdit document only. The hit must be
    // the exact element at the press, never just one of its ancestors.
    struct TitleBar {
        enum Hit { case window, toolbarBackground, button, documentIcon, content, unknown }
        let owner: UInt32
        var width: Float
        var height: Float
        var hit: Hit

        func permits(_ point: Location, in id: UInt32) -> Bool {
            owner == id && width.isFinite && height.isFinite &&
                point.x >= 0 && point.x < width && point.y >= 0 && point.y < height &&
                (hit == .window || hit == .toolbarBackground)
        }
    }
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
        var title: TitleBar?
    }
    private struct Down {
        let sequence: UInt32
        let point: Location
        let target: Evidence
        var moved = false
    }
    private var down: Down?
    private var offeredWindows = Set<UInt32>()
    private var moving: UInt32?
    private(set) var asks: [(UInt32, Host)] = []

    // One model per connection. Called after HELLO and WINDOW in a
    // fixture where every offered window supports this decision.
    mutating func offered(_ id: UInt32) {
        guard id != 0 else { return }
        if offeredWindows.isEmpty { asks.append((id, .ask(1, 0))) }
        offeredWindows.insert(id)
    }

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
        moving = nil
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
        case .leave(let who) where actor == who && (down?.target.window == id || moving == id):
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
                if target.kind == .title {
                    guard safe, offeredWindows.contains(id), n != 0, target.geometry != 0,
                          target.title?.permits(point, in: id) == true
                    else { return answer(id, n, .unsupported) }
                    // A viewer can only start a move while the button is down.
                    asks.append((id, .ask(1, n)))
                    moving = id
                    return answer(id, n, .passed)
                }
                guard safe, target.writable, target.kind == .text || target.kind == .button
                else { return answer(id, n, .unsupported) }
                down = Down(sequence: n, point: point, target: target)
                return
            }
            if let moving {
                self.moving = nil
                return answer(id, n, moving == id && safe ? .passed : .dropped)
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
