import Foundation

enum FrontStep: String, CaseIterable, Codable {
    case click, doubleClick, rightClick, scroll, drag, letter, selectAll
    enum Part: Equatable {
        case left(Bool, Int), right(Bool), move(Int), wheel, key(Bool)
    }
    var parts: [Part] {
        switch self {
        case .click: [.left(true, 1), .left(false, 1)]
        case .doubleClick: [.left(true, 1), .left(false, 1), .left(true, 2), .left(false, 2)]
        case .rightClick: [.right(true), .right(false)]
        case .scroll: [.wheel]
        case .drag: [.left(true, 1), .move(1), .move(2), .move(3), .left(false, 1)]
        case .letter, .selectAll: [.key(true), .key(false)]
        }
    }
}

enum FrontCommand: Codable {
    case activate, status, yieldToController, prepare(FrontStep, Int64), watch(Int64), read
}

struct FrontReading: Codable {
    let window: UInt32
    var active = false
    var focused = false
    var start = CGPoint.zero
    var end = CGPoint.zero
    var received = false
    var changed = false
    var unexpected = false

    var quiet: Bool { !received && !changed && !unexpected && !active && !focused }
    var ready: Bool { active && focused && !unexpected }
    func inside(_ frame: CGRect) -> Bool {
        let interior = frame.insetBy(dx: 5, dy: 5)
        return window != 0 && interior.contains(start) && interior.contains(end)
    }
}

struct FrontReport {
    enum Stop: String, Error {
        case startup, focus, fixture, inactiveWindow, manualInput, timeout, access, interrupted, event
    }
    enum Result: String {
        case confirmed, receivedOnly, effectOnly, unseen
    }

    private var rows = ["Qoo Input Probe 6 · foreground"]
    private var failed = false
    private var count = 0

    mutating func group(swift: Bool, second: Bool) {
        rows.append((swift ? "SwiftUI " : "AppKit ") + (second ? "B" : "A"))
    }

    mutating func record(_ step: FrontStep, target: FrontReading, other: FrontReading) throws {
        guard other.quiet else { throw Stop.inactiveWindow }
        guard !target.unexpected else { throw Stop.manualInput }
        guard target.ready else { throw Stop.focus }
        let result: Result = target.changed ? (target.received ? .confirmed : .effectOnly)
                                             : (target.received ? .receivedOnly : .unseen)
        rows.append("  " + step.rawValue + " " + result.rawValue + " · other quiet")
        failed = failed || result != .confirmed
        count += 1
    }

    func summary(_ stop: Stop? = nil) -> String {
        let complete = count == 4 * FrontStep.allCases.count && !failed
        return (rows + [stop.map { "Stopped · " + $0.rawValue } ?? (complete ? "PASS" : "Inconclusive")])
            .joined(separator: "\n")
    }
}
