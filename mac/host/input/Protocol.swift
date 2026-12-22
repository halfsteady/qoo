import Foundation
#if canImport(CoreGraphics)
import CoreGraphics
#endif

// Only the controller's child can write to the observation pipe. Nothing
// on either pipe names another process, supplies key text or starts a trial
// in the controller.
enum Control: String, Codable {
    case first, second, other, normal, accepts, scroll
    var identifier: String { "qoo.fixture." + rawValue }
}

enum Trial: String, CaseIterable, Codable {
    case key, press, click, clickID, clickWindow, firstMouse, firstMouseID, firstMouseWindow, scroll, scrollID
    case focusSecond, keySecond, focusOther, keyOther

    // Keep the focused field and following key in one process. Other
    // trials get independent responders, activation and tracking loops.
    static let groups: [[Trial]] = [
        [.key], [.press], [.click], [.clickID], [.clickWindow],
        [.firstMouse], [.firstMouseID], [.firstMouseWindow], [.scroll], [.scrollID],
        [.focusSecond, .keySecond], [.focusOther, .keyOther]
    ]

    var control: Control {
        switch self {
        case .key: return .first
        case .press, .click, .clickID, .clickWindow: return .normal
        case .firstMouse, .firstMouseID, .firstMouseWindow: return .accepts
        case .scroll, .scrollID: return .scroll
        case .focusSecond, .keySecond: return .second
        case .focusOther, .keyOther: return .other
        }
    }
    var key: Bool { self == .key || self == .keySecond || self == .keyOther }
    var focus: Bool { self == .focusSecond || self == .focusOther }
    var click: Bool { control == .accepts || (control == .normal && self != .press) }
    var withID: Bool { self == .clickID || self == .firstMouseID || self == .scrollID }
    var windowEvent: Bool { self == .clickWindow || self == .firstMouseWindow }
}

enum Command: Codable {
    case sampleStartup, arm(Trial, Int64), measure(Int64)
}

enum Reply: Codable {
    case ready(UInt32, UInt32)
    case startup(FixtureFocus)
    case armed(Int64, CGPoint, CGPoint)
    case focus(Int64, String?, Bool, TimeInterval)
    case tracking(Int64, Observation)
    case measured(Int64, Observation)
    case stopped(String)
}

// Launch can temporarily give B focus before any input has been sent.
// A samples both processes before allowing the first arm in each group.
struct FixtureFocus: Codable {
    let active: Bool
    let key: String?
    let changes: Int
    let yielded: Bool
    let parentMatches: Bool

    static func sameExecutable(_ parent: URL?, _ own: URL?) -> Bool {
        guard let parent, let own, parent.isFileURL, own.isFileURL else { return false }
        return parent.resolvingSymlinksInPath().path == own.resolvingSymlinksInPath().path
    }
}

struct Startup {
    enum Front: Equatable {
        case a, b, unknown, other(String?)

        var label: String {
            switch self {
            case .a: return "A"
            case .b: return "B"
            case .unknown: return "unknown"
            case .other: return "other"
            }
        }

        var stopDetail: String {
            guard case .other(let id) = self else { return "" }
            return " bundle=\(id ?? "unknown")"
        }

        func canRecover(active: Bool, childRunning: Bool) -> Bool {
            self == .a && active && !childRunning
        }
    }
    enum Decision { case wait, activateA, restoreEditor, ready }
    private var firstStable: TimeInterval?
    private var lastChange = 0
    private var requested = false
    private(set) var losses = 0
    private(set) var detail = "waiting for B"

    mutating func lostFocus() {
        losses += 1
        firstStable = nil
    }

    mutating func sample(front: Front, active: Bool, key: Bool, editing: Bool,
                         b: FixtureFocus, at time: TimeInterval) throws -> Decision {
        detail = "front=\(front.label) A(active=\(active),key=\(key),editing=\(editing),losses=\(losses))"
            + " B(active=\(b.active),key=\(b.key ?? "-"),changes=\(b.changes),yielded=\(b.yielded))"
        if !b.parentMatches { detail += " parent mismatch" }
        if case .other = front {
            throw ProbeFailure.stopped("Another app became frontmost during setup" + front.stopDetail)
        }
        if b.changes != lastChange {
            firstStable = nil
            lastChange = b.changes
        }
        guard front == .a, active, key, editing, !b.active, b.key == nil else {
            firstStable = nil
            if front == .b && b.parentMatches && b.yielded && !requested {
                requested = true
                return .activateA
            }
            if front == .a && active && (!key || !editing) { return .restoreEditor }
            return .wait
        }
        if let firstStable, time - firstStable >= 0.2 { return .ready }
        if firstStable == nil { firstStable = time }
        return .wait
    }
}

struct Observation: Codable {
    var before = "none", after = "none"
    var key = false
    var changed: Control?
    var down: String?, up: String?
    var firstMouseAsked = false
    var mouseDown: Control?, action: Control?
    var scroll = false
    var offset = 0.0

    // Event arrival, routing, and effect are independent observations.
    func result(_ trial: Trial, axSucceeded: Bool) -> String {
        if trial.focus { return axSucceeded ? "AX readback confirmed" : "AX unconfirmed" }
        if trial.key {
            if key, let changed {
                return changed == trial.control ? "confirmed" : "routed to \(changed.rawValue)"
            }
        } else if trial == .press {
            if axSucceeded && action == trial.control { return "confirmed" }
        } else if trial.control == .scroll {
            if scroll && abs(offset) >= 1 { return "confirmed" }
        } else if down != nil && mouseDown == trial.control && action == trial.control {
            return "confirmed"
        }
        return "unconfirmed"
    }

    func line(_ trial: Trial, ax: String, succeeded: Bool) -> String {
        let verdict = result(trial, axSucceeded: succeeded)
        var details = "responder=\(before)→\(after)"
        if trial.key {
            details += " keyDown=\(key) qIn=\(changed?.rawValue ?? "-")"
        } else if trial.click {
            details += " down=\(down ?? "-") up=\(up ?? "-")"
            details += " askedFirst=\(firstMouseAsked) mouseDown=\(mouseDown?.rawValue ?? "-")"
        } else if trial.control == .scroll {
            details += " wheel=\(scroll) delta=\(offset)"
        }
        if trial.click || trial == .press { details += " action=\(action?.rawValue ?? "-")" }
        if !ax.isEmpty { details += " " + ax }
        return "\(trial.rawValue) — \(verdict)  \(details)"
    }
}

struct FocusEvidence {
    let sent: TimeInterval
    private(set) var key: String?
    private(set) var active: Int?
    var tookFocus: Bool { key != nil || active != nil }

    init(sent: TimeInterval) { self.sent = sent }

    mutating func record(window: String?, activated: Bool, at time: TimeInterval) throws {
        guard time >= sent else { throw ProbeFailure.stopped("B gained focus before dispatch") }
        let ms = Int(((time - sent) * 1000).rounded())
        if let window, key == nil { key = "\(window)@\(ms)ms" }
        if activated && active == nil { active = ms }
    }

    var summary: String {
        guard tookFocus else { return "" }
        let activation = active.map { "\($0)ms" } ?? "-"
        return "  B took the focus, key=\(key ?? "-") active=\(activation)"
    }
}

enum ProbeFailure: Error { case stopped(String) }

// Only the read-only hit test may repeat. Leave the main queue free between
// attempts so focus changes and interruptions can still stop preparation.
@MainActor func findControl<T>(_ lookup: () throws -> T?) async throws -> (hit: T?, tries: Int) {
    let deadline = ContinuousClock.now + .seconds(1)
    var tries = 0
    while ContinuousClock.now < deadline {
        tries += 1
        let hit = try lookup()
        guard ContinuousClock.now < deadline else { break }
        if let hit { return (hit, tries) }
        guard ContinuousClock.now + .milliseconds(100) < deadline else { break }
        try await Task.sleep(for: .milliseconds(100))
    }
    return (nil, tries)
}

// A delayed acknowledgment from the previous step must never arm input.
struct SequenceGuard {
    private enum Phase { case waiting, arming, preparing, dispatched, measuring, done }
    private var phase = Phase.waiting
    private(set) var index = 0
    private(set) var tag = Int64.random(in: 1...Int64(Int32.max))
    let steps: [Trial]
    let setupOnly: Bool
    init(_ steps: [Trial], setupOnly: Bool = false) {
        self.steps = steps
        self.setupOnly = setupOnly
    }
    var step: Trial? { steps.indices.contains(index) ? steps[index] : nil }
    var inFlight: Bool { phase == .dispatched || phase == .measuring }

    mutating func begin() throws {
        guard phase == .waiting else { throw ProbeFailure.stopped("Repeated ready") }
        phase = .arming
    }
    mutating func prepare(_ token: Int64) throws -> Trial {
        guard phase == .arming, tag == token, let step else { throw ProbeFailure.stopped("Unexpected arm") }
        phase = .preparing
        return step
    }
    mutating func dispatch(_ token: Int64) throws -> Trial {
        guard !setupOnly, phase == .preparing, tag == token, let step else { throw ProbeFailure.stopped("Unexpected dispatch") }
        phase = .dispatched
        return step
    }
    mutating func measure(_ token: Int64) throws {
        guard phase == .dispatched, tag == token else { throw ProbeFailure.stopped("Unexpected measurement") }
        phase = .measuring
    }
    mutating func complete(_ token: Int64) throws -> Trial {
        guard phase == .measuring, tag == token, let current = step else {
            throw ProbeFailure.stopped("Unexpected report")
        }
        index += 1
        tag += 1
        phase = step == nil ? .done : .arming
        return current
    }
}

func send<T: Encodable>(_ value: T, to handle: FileHandle) throws {
    var data = try JSONEncoder().encode(value)
    data.append(10)
    try handle.write(contentsOf: data)
}

// Keep the main queue free for AppKit and AX callbacks. Preserve pipe order.
func receive<T: Decodable & Sendable>(_ type: T.Type, from handle: FileHandle,
                                     deliver: @escaping @MainActor @Sendable (T?) -> Void) {
    DispatchQueue.global().async {
        defer { DispatchQueue.main.async { deliver(nil) } }
        var pending = Data()
        while true {
            let chunk = handle.availableData
            guard !chunk.isEmpty else { return }
            pending.append(chunk)
            guard pending.count < 16384 else { return }
            while let end = pending.firstIndex(of: 10) {
                guard let message = try? JSONDecoder().decode(type, from: pending[..<end]) else { return }
                pending.removeSubrange(...end)
                DispatchQueue.main.async { deliver(message) }
            }
        }
    }
}
