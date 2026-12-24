import Foundation
import CoreGraphics

// Synthetic text only. The target represents one verified, writable text
// element. The revision changes on edits, including equal-length replacements.
private struct Target: Equatable {
    var actor = 1, window = 1, element = 1, geometry = 1, revision = 1
}

private enum Unit {
    case caret, word, paragraph

    var next: Unit {
        switch self {
        case .caret: return .word
        case .word: return .paragraph
        case .paragraph: return .caret
        }
    }

    func range(in page: Page, at point: CGPoint, dragging: Bool = false) -> NSRange? {
        guard point.x.isFinite, point.y.isFinite, abs(point.x) <= 65536, abs(point.y) <= 65536,
              let caret = page.caret(at: point) else { return nil }
        let insertion = NSRange(location: caret, length: 0)
        guard self != .caret else { return insertion }
        guard var hit = page.glyph(at: point), page.valid(hit) else { return nil }
        if hit.length == 0 {
            // The hit itself says nothing about the index. Use the proven
            // caret, looking forward at a line start and back at its end.
            guard dragging, page.count > 0 else { return insertion }
            guard let row = page.line(caret), let line = page.span(row), page.valid(line) else { return nil }
            let atStart = caret == line.location && caret < page.count
            let index = atStart ? caret : caret - 1
            guard index >= 0, let part = page.glyph(index), page.valid(part),
                  NSLocationInRange(index, part) else { return nil }
            hit = part
        }
        // Use the glyph, not the nearest caret. The right half of the
        // final letter still belongs to its word. Only fixtures have the
        // entire string available. This is not a proposed AX content read.
        guard page.value.rangeOfComposedCharacterSequence(at: hit.location) == hit else { return nil }
        if self == .paragraph { return page.value.paragraphRange(for: hit) }
        var word = hit
        page.value.enumerateSubstrings(in: NSRange(location: 0, length: page.count),
                                       options: [.byWords, .substringNotRequired]) { _, range, _, stop in
            if NSLocationInRange(hit.location, range) { word = range }
            if NSMaxRange(range) > hit.location { stop.pointee = true }
        }
        return word
    }
}

private struct SelectionGesture {
    private struct Press {
        let target: Target
        let time: TimeInterval
        let point: CGPoint
        let unit: Unit
        let origin: NSRange

        func near(_ p: CGPoint) -> Bool {
            abs(point.x - p.x) <= 3 && abs(point.y - p.y) <= 3
        }
    }

    let interval: TimeInterval
    private var previous: Press?
    private var held: Press?
    private var dragging = false
    private var preview: TextChange?

    init(interval: TimeInterval) { self.interval = interval }

    mutating func cancel() {
        previous = nil
        held = nil
        dragging = false
        preview = nil
    }

    mutating func down(_ target: Target, on page: Page, at point: CGPoint, time: TimeInterval) {
        var unit = Unit.caret
        if let last = previous, last.target == target, last.near(point),
           time >= last.time, time - last.time <= interval {
            unit = last.unit.next
        }
        cancel()
        guard time.isFinite, let origin = unit.range(in: page, at: point) else { return }
        held = Press(target: target, time: time, point: point, unit: unit, origin: origin)
    }

    // Return only new selection writes. An up at the last preview position
    // ends the gesture without sending the same selection twice.
    mutating func update(_ target: Target, on page: Page, at point: CGPoint, up: Bool = false) -> TextChange? {
        guard let start = held else { return nil }
        guard target == start.target, page.valid(start.origin),
              point.x.isFinite, point.y.isFinite else {
            cancel()
            return nil
        }
        if !start.near(point) { dragging = true }
        guard dragging || up else { return nil }
        // A jump into blank space can still identify a line boundary.
        // Keep the last preview only when there is no reliable position.
        let tip: NSRange
        if dragging {
            guard let hit = start.unit.range(in: page, at: point, dragging: true) else {
                if up { cancel() }
                return nil
            }
            tip = hit
        } else {
            tip = start.origin
        }
        let anchor = tip.location < start.origin.location ? NSMaxRange(start.origin) : start.origin.location
        let change = TextChange(selection: NSUnionRange(start.origin, tip), anchor: anchor)
        let changed = preview != change
        if up {
            let click = !dragging
            cancel()
            if click { previous = start }
        } else {
            preview = change
        }
        return changed ? change : nil
    }
}

func checkSelectionGestures() {
    let page = Page(value: "one two three\nfour five\n")
    let target = Target()
    var gesture = SelectionGesture(interval: 0.5)
    func p(_ x: Int, _ y: Int = 5) -> CGPoint { CGPoint(x: x, y: y) }
    func click(_ x: Int, _ time: TimeInterval, on text: Page = page, as who: Target = target) -> NSRange? {
        gesture.down(who, on: text, at: p(x), time: time)
        return gesture.update(who, on: text, at: p(x), up: true)?.selection
    }
    func move(_ x: Int, _ y: Int = 5, up: Bool = false) -> TextChange? {
        gesture.update(target, on: page, at: p(x, y), up: up)
    }
    gesture.down(target, on: page, at: p(41), time: 1)
    precondition(move(43) == nil)
    precondition(move(71) == TextChange(selection: NSRange(location: 4, length: 3), anchor: 4))
    precondition(move(72) == nil)
    precondition(move(11) == TextChange(selection: NSRange(location: 1, length: 3), anchor: 4))
    precondition(move(41)?.selection == NSRange(location: 4, length: 0))
    precondition(move(41, up: true) == nil)
    precondition(move(71) == nil)
    precondition(click(41, 1.1)?.length == 0)
    print("PASS continuous selection, reversal, duplicate motion, release and click after drag")

    gesture.cancel()
    gesture.down(target, on: page, at: p(41), time: 1.2)
    precondition(move(71)?.selection == NSRange(location: 4, length: 3))
    precondition(move(20, -50) == nil)
    precondition(move(71) == nil)
    precondition(move(11)?.selection == NSRange(location: 1, length: 3))
    precondition(move(11, up: true) == nil)
    gesture.down(target, on: page, at: p(41), time: 1.3)
    precondition(move(71)?.selection == NSRange(location: 4, length: 3))
    precondition(move(20, -50) == nil && move(20, -50, up: true) == nil)
    precondition(move(11) == nil && move(11, up: true) == nil)
    precondition(click(41, 1.4)?.length == 0)
    print("PASS dragging outside and back, release outside retains the last preview and ends the drag")

    gesture.cancel()
    gesture.down(target, on: page, at: p(41), time: 1.5)
    precondition(move(250) == TextChange(selection: NSRange(location: 4, length: 9), anchor: 4))
    precondition(move(20, 90)?.selection == NSRange(location: 4, length: page.count - 4))
    precondition(move(71)?.selection == NSRange(location: 4, length: 3))
    precondition(move(-20, up: true)?.selection == NSRange(location: 0, length: 4))
    _ = click(51, 1.6)
    gesture.down(target, on: page, at: p(51), time: 1.7)
    precondition(move(250)?.selection == NSRange(location: 4, length: 9))
    precondition(move(-20, 25, up: true)?.selection == NSRange(location: 4, length: 14))
    _ = click(51, 1.8)
    _ = click(51, 1.85)
    gesture.down(target, on: page, at: p(51), time: 1.9)
    precondition(move(250)?.selection == NSRange(location: 0, length: 14))
    precondition(move(20, 90, up: true)?.selection == NSRange(location: 0, length: page.count))
    print("PASS drag jumps to line and document boundaries, return to text, word and paragraph margins")

    gesture.cancel()
    precondition(click(69, 2) == NSRange(location: 7, length: 0))
    precondition(click(68, 2.1) == NSRange(location: 4, length: 3))
    precondition(click(68, 2.2) == NSRange(location: 0, length: 14))
    precondition(click(68, 2.3)?.length == 0)
    precondition(click(68, 3)?.length == 0)
    precondition(click(78, 3.1)?.length == 0)
    precondition(click(78, 3.0)?.length == 0)
    let wrapped = Page(value: "one two\nthree", wrapped: [
        NSRange(location: 0, length: 4), NSRange(location: 4, length: 4), NSRange(location: 8, length: 5)])
    for i in 0...2 {
        let r = click(12, 4 + Double(i) / 10, on: wrapped)
        if i == 2 { precondition(r == NSRange(location: 0, length: 8)) }
    }
    print("PASS word at right edge, paragraph across a wrap, fourth click and time or distance reset")

    _ = click(51, 5)
    gesture.down(target, on: page, at: p(51), time: 5.1)
    precondition(move(89) == TextChange(selection: NSRange(location: 4, length: 9), anchor: 4))
    precondition(move(21) == TextChange(selection: NSRange(location: 0, length: 7), anchor: 7))
    precondition(move(11, 25, up: true)?.selection == NSRange(location: 4, length: 14))
    _ = click(51, 6)
    _ = click(51, 6.1)
    gesture.down(target, on: page, at: p(51), time: 6.2)
    precondition(move(11, 25, up: true)?.selection == NSRange(location: 0, length: page.count))
    let unicode = Page(value: "cafe\u{301} 👍🏽!")
    _ = click(32, 7, on: unicode)
    precondition(click(32, 7.1, on: unicode) == NSRange(location: 0, length: 5))
    _ = click(62, 8, on: unicode)
    precondition(click(62, 8.1, on: unicode) == NSRange(location: 6, length: 4))
    _ = click(250, 9)
    precondition(click(250, 9.1) == NSRange(location: 13, length: 0))
    let empty = Page(value: "")
    for i in 0...2 {
        precondition(click(10, 9.3 + Double(i) / 10, on: empty) == NSRange(location: 0, length: 0))
    }
    let broken = Page(value: "👍🏽", partial: true)
    precondition(click(1, 9.6, on: broken) == nil)
    print("PASS word and paragraph drags, combining marks, emoji and empty space")

    for changed in [Target(actor: 2), Target(window: 2), Target(element: 2),
                    Target(geometry: 2), Target(revision: 2)] {
        _ = click(51, 10)
        precondition(click(51, 10.1, as: changed)?.length == 0)
        gesture.down(target, on: page, at: p(51), time: 11)
        precondition(move(71) != nil)
        precondition(gesture.update(changed, on: page, at: p(91)) == nil)
        precondition(move(81, up: true) == nil)
    }
    gesture.down(target, on: page, at: p(51), time: 12)
    gesture.cancel()
    precondition(move(11, up: true) == nil)
    gesture.down(target, on: page, at: p(51), time: 13)
    precondition(gesture.update(target, on: page, at: CGPoint(x: CGFloat.nan, y: 0)) == nil)
    precondition(move(11, up: true) == nil)
    print("PASS cancellation, invalid motion and changes of actor, target, geometry or document revision")
}
