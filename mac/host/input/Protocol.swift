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
    case key, press, click, clickID, firstMouse, firstMouseID, scroll
    case focusSecond, keySecond, focusOther, keyOther

    var control: Control {
        switch self {
        case .key: return .first
        case .press, .click, .clickID: return .normal
        case .firstMouse, .firstMouseID: return .accepts
        case .scroll: return .scroll
        case .focusSecond, .keySecond: return .second
        case .focusOther, .keyOther: return .other
        }
    }
    var key: Bool { self == .key || self == .keySecond || self == .keyOther }
    var focus: Bool { self == .focusSecond || self == .focusOther }
    var click: Bool { control == .accepts || (control == .normal && self != .press) }
    var withID: Bool { self == .clickID || self == .firstMouseID }
}

enum Command: Codable {
    case arm(Trial, Int64), measure(Int64)
}

enum Reply: Codable {
    case ready(UInt32, UInt32)
    case armed(Int64, CGPoint)
    case measured(Int64, Observation)
    case stopped(String)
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
        } else if trial == .scroll {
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
        } else if trial == .scroll {
            details += " wheel=\(scroll) delta=\(offset)"
        }
        if trial.click || trial == .press { details += " action=\(action?.rawValue ?? "-")" }
        if !ax.isEmpty { details += " " + ax }
        return "\(trial.rawValue) — \(verdict)  \(details)"
    }
}

enum ProbeFailure: Error { case stopped(String) }

// A delayed acknowledgment from the previous step must never arm input.
struct SequenceGuard {
    private enum Phase { case waiting, arming, dispatched, measuring, done }
    private var phase = Phase.waiting
    private(set) var index = 0
    private(set) var tag = Int64.random(in: 1...Int64(Int32.max))
    var step: Trial? { index < Trial.allCases.count ? Trial.allCases[index] : nil }

    mutating func begin() throws {
        guard phase == .waiting else { throw ProbeFailure.stopped("Repeated ready") }
        phase = .arming
    }
    mutating func dispatch(_ token: Int64) throws -> Trial {
        guard phase == .arming, tag == token, let step else { throw ProbeFailure.stopped("Unexpected arm") }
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
