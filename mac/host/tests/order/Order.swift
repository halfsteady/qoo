// Test model only. The caller supplies one already approved turn and window IDs
// unique for this connection. Nothing here can target a process or an OS window.
struct PretendPoster {
    enum Event: Equatable {
        case text(String)
        case key(UInt16, Bool, Bool) // mapped key, down, repeat
        case button(UInt8, Bool)
        case motion(Location)
        case scroll(Location, Float, Float, Bool, Bool)
    }
    struct Post: Equatable {
        let id: UInt32
        let event: Event
    }
    var layout: [UInt32: UInt16] = [:]
    var refuseNextPress = false
    private(set) var posts: [Post] = []

    mutating func post(_ id: UInt32, _ event: Event) -> Bool {
        if refuseNextPress {
            switch event {
            case .button(_, true), .key(_, true, _), .text:
                refuseNextPress = false
                return false
            default: break
            }
        }
        posts.append(Post(id: id, event: event))
        return true
    }
}

struct InputOrder {
    enum Outcome: UInt8 { case passed, noTurn, stale, unsupported, dropped }
    private struct Work {
        let id: UInt32
        let message: Viewer
    }
    private enum Press: Equatable {
        case key(UInt16), letter(UInt32) // use the letter only for a missing code
        case button(UInt8)
    }
    private struct Held {
        let id: UInt32
        let press: Press
        // A text down is atomic. Remember its matching up without posting it.
        let release: PretendPoster.Event?
    }

    var poster = PretendPoster()
    private(set) var results: [(UInt32, Host)] = []
    private var turn: ActorID?
    private var geometry: [UInt32: UInt32] = [:]
    private var focus: UInt32?
    private var pending: [Work] = []
    private var held: [Held] = []
    private var ended = false
    static let limit = 64

    mutating func begin(_ actor: ActorID, windows: [UInt32: UInt32]) {
        guard !ended else { return }
        stop()
        turn = actor
        geometry = windows
    }

    mutating func resize(_ id: UInt32, to number: UInt32) {
        if let old = geometry[id], number > old { geometry[id] = number }
    }

    // Lock, sleep, or loss of control requires a fresh turn. Disconnect is final.
    mutating func stop(disconnect: Bool = false) {
        cancel()
        turn = nil
        focus = nil
        geometry.removeAll()
        ended = ended || disconnect
    }

    // Stop delivery immediately if the target disappears or loses approval.
    mutating func untick(_ id: UInt32) {
        cancel(id)
        geometry.removeValue(forKey: id)
        if focus == id { focus = nil }
    }

    private mutating func finish(_ work: Work, _ outcome: Outcome) {
        switch work.message {
        case .button(_, let n, _, _, _), .scroll(_, let n, _, _, _, _, _),
             .key(_, let n, _, _, _, _, _, _):
            results.append((work.id, .result(n, outcome.rawValue)))
        default: break
        }
    }

    // Revocation and turn changes bypass the FIFO, including queued releases.
    private mutating func cancel(_ id: UInt32? = nil) {
        let waiting = pending
        pending.removeAll()
        for work in waiting {
            if id == nil || id == work.id { finish(work, .dropped) }
            else { pending.append(work) }
        }
        releaseHeld(id)
    }

    private mutating func releaseHeld(_ id: UInt32?, keyboard: Bool? = nil) {
        for i in held.indices.reversed() {
            let item = held[i]
            guard id == nil || item.id == id else { continue }
            let key: Bool
            if case .button = item.press { key = false } else { key = true }
            if keyboard == nil || keyboard == key { release(i) }
        }
    }

    private mutating func release(_ i: Int) {
        let item = held.remove(at: i)
        if let event = item.release { _ = poster.post(item.id, event) }
    }

    // Focus selects the target for newly arriving keys. Release the old keys
    // in wire order. Earlier work stays bound to its original approved window.
    mutating func receive(_ id: UInt32, _ message: Viewer) {
        let work = Work(id: id, message: message)
        let actor: ActorID
        switch message {
        case .focus(let a, _), .leave(let a), .motion(let a, _),
             .key(let a, _, _, _, _, _, _, _), .button(let a, _, _, _, _),
             .scroll(let a, _, _, _, _, _, _): actor = a
        default: return
        }
        guard actor == turn else { return finish(work, .noTurn) }
        if case .focus(_, let on) = message {
            if let old = focus, on ? old != id : old == id {
                focus = nil
                enqueue(Work(id: old, message: .focus(actor, false)))
            }
            if on && geometry[id] != nil { focus = id }
            return
        }
        guard geometry[id] != nil else { return finish(work, .unsupported) }
        if case .key = message, focus != id { return finish(work, .noTurn) }
        enqueue(work)
    }

    private mutating func enqueue(_ work: Work) {
        if case .motion = work.message, let last = pending.last,
           last.id == work.id, case .motion = last.message {
            pending[pending.count - 1] = work
            return
        }
        guard pending.count < Self.limit else {
            // Never strand a down by discarding only its matching up.
            stop()
            return finish(work, .dropped)
        }
        pending.append(work)
    }

    mutating func drain() {
        while !pending.isEmpty {
            let work = pending.removeFirst()
            let outcome = deliver(work)
            finish(work, outcome)
        }
    }

    private mutating func deliver(_ work: Work) -> Outcome {
        let id = work.id
        guard let number = geometry[id] else { return .dropped }
        switch work.message {
        case .focus(_, false):
            releaseHeld(id, keyboard: true)
        case .leave:
            releaseHeld(id, keyboard: false)
        case .motion(_, let point):
            guard number == point.geometry else { return .stale }
            return poster.post(id, .motion(point)) ? .passed : .unsupported
        case .scroll(_, _, let point, let dx, let dy, let finger, let end):
            guard number == point.geometry else { return .stale }
            return poster.post(id, .scroll(point, dx, dy, finger, end)) ? .passed : .unsupported
        case .button(_, _, let point, let button, let down):
            let press = Press.button(button)
            let i = held.firstIndex { $0.press == press }
            if !down {
                guard let i, held[i].id == id else { return .unsupported }
                release(i)
                return .passed
            }
            guard number == point.geometry else { return .stale }
            guard i == nil, held.count < Self.limit, poster.post(id, .button(button, true)) else { return .unsupported }
            held.append(Held(id: id, press: press, release: .button(button, false)))
        case .key(_, _, let key, let letter, let down, let repeated, _, let text):
            let press = key == UInt16.max ? Press.letter(letter) : Press.key(key)
            let i = held.firstIndex { $0.press == press && $0.id == id }
            if !down {
                guard let i else { return .unsupported }
                release(i)
            } else if !text.isEmpty {
                // A text-only compose result may have no matching wire up.
                let tracked = key != UInt16.max || letter != 0
                if tracked && (repeated != (i != nil) || (!repeated && held.count >= Self.limit)) {
                    return .unsupported
                }
                guard poster.post(id, .text(text)) else { return .unsupported }
                if tracked && !repeated { held.append(Held(id: id, press: press, release: nil)) }
            } else if repeated {
                guard let i, case .key(let mapped, _, _) = held[i].release,
                      poster.post(id, .key(mapped, true, true)) else { return .unsupported }
            } else {
                let mapped = poster.layout[letter] ?? key
                guard i == nil, held.count < Self.limit, mapped != UInt16.max,
                      poster.post(id, .key(mapped, true, false)) else { return .unsupported }
                held.append(Held(id: id, press: press, release: .key(mapped, false, false)))
            }
        default: return .unsupported
        }
        return .passed
    }
}
