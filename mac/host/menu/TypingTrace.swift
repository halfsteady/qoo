import Synchronization

// One local Check Typing run. A timeout on the main actor can report
// progress while the driver is waiting for another process. Never hold
// the lock across a lookup or retain an Accessibility object in the log.
final class TypingTrace: Sendable {
    enum Step: String {
        case inventory, document, validate, main, focuswindow, focuselement
        case field, layout, selection, writable, recheck, final
    }
    private enum Answer: String { case value, missing, error }
    private struct Entry {
        let step: Step
        let start = ContinuousClock.now
        var answer: Answer?
    }
    private let start = ContinuousClock.now
    private let entries = Mutex<[Entry]>([])

    func begin(_ step: Step) {
        entries.withLock { $0.append(Entry(step: step)) }
    }

    // Sample all three answers before evaluating them in the usual order.
    func read<T>(_ step: Step, _ lookup: () throws -> T?) -> Result<T?, Error> {
        begin(step)
        let result = Result(catching: lookup)
        let answer: Answer
        switch result {
        case .success(.some): answer = .value
        case .success(nil): answer = .missing
        case .failure: answer = .error
        }
        entries.withLock { $0[$0.count - 1].answer = answer }
        return result
    }

    func line(_ reason: InputReason?) -> String {
        func ms(_ from: ContinuousClock.Instant, _ to: ContinuousClock.Instant) -> Int64 {
            let t = from.duration(to: to).components
            return t.seconds * 1000 + t.attoseconds / 1_000_000_000_000_000
        }
        let (steps, end) = entries.withLock { ($0, ContinuousClock.now) }
        var line = "typing=\(reason?.rawValue ?? "ready") ms=\(ms(start, end))"
        for (i, entry) in steps.enumerated() {
            let next = i + 1 < steps.count ? steps[i + 1].start : end
            let key = entry.step.rawValue
            if let answer = entry.answer { line += " \(key)=\(answer.rawValue)" }
            line += " \(key)_ms=\(ms(entry.start, next))"
        }
        return line
    }
}
