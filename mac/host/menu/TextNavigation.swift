import Foundation
import CoreGraphics

// UTF-16 offsets, screen points. Keep all text and AX objects on the
// worker. The host only needs a bounded neighborhood to check a glyph.
protocol TextLayout {
    var count: Int { get }
    func string(_ range: NSRange) -> String?
    func glyph(_ index: Int) -> NSRange?
    func glyph(at point: CGPoint) -> NSRange?
    func bounds(_ range: NSRange) -> CGRect?
    func line(_ index: Int) -> Int?
    func span(_ line: Int) -> NSRange?
}

struct TextKey: Sendable {
    enum Action: Sendable {
        case insert(String), newline, tab, erase(back: Bool), all
        case left, right, up, down, home, end
    }
    let action: Action
    let shift: Bool

    var insertion: String? {
        switch action {
        case .insert(let text): return text
        case .newline: return "\n"
        case .tab: return "\t"
        default: return nil
        }
    }

    // Only used after both keys were admitted for a multiline document.
    init?(joining first: TextKey, _ second: TextKey) {
        guard let a = first.insertion, let b = second.insertion,
              a.utf8.count + b.utf8.count <= 65535 else { return nil }
        action = .insert(a + b)
        shift = false
    }

    init?(_ code: UInt16, letter: UInt32, held: UInt8, text: String) {
        shift = held & 1 != 0
        let modifiers = held & ~UInt8(16)
        if !text.isEmpty {
            guard modifiers <= 1, !text.unicodeScalars.contains(where: { $0.value < 32 || $0.value == 127 })
            else { return nil }
            action = .insert(text)
        } else if modifiers == 8 && (letter == 97 || (letter == 0 && code == 0)) {
            action = .all
        } else {
            guard modifiers <= 1 else { return nil }
            switch code {
            case 48 where !shift: action = .tab
            case 36, 76: action = .newline
            case 51, 117: action = .erase(back: code == 51)
            case 123: action = .left
            case 124: action = .right
            case 125: action = .down
            case 126: action = .up
            case 115: action = .home
            case 119: action = .end
            default: return nil
            }
        }
    }
}

struct TextChange: Equatable {
    let selection: NSRange
    var replacement: String?
    var anchor: Int?
}

extension TextLayout {
    func valid(_ r: NSRange) -> Bool {
        (0...count).contains(r.location) && (0...(count - r.location)).contains(r.length)
    }

    // AX can return part of a composed character or a ligature spanning
    // several. Require the range to agree with the surrounding string.
    private func character(_ index: Int) -> NSRange? {
        guard index >= 0, index < count, let r = glyph(index), valid(r), r.length > 0,
              NSLocationInRange(index, r), r.length <= 64 else { return nil }
        let start = max(0, r.location - 32)
        let end = min(count, NSMaxRange(r) + 32)
        let context = NSRange(location: start, length: end - start)
        guard let sample = string(context), sample.utf16.count == context.length else { return nil }
        let actual = (sample as NSString).rangeOfComposedCharacterSequence(at: index - start)
        guard actual.location + start == r.location, actual.length == r.length else { return nil }
        return r
    }

    private func rect(_ r: NSRange) -> CGRect? {
        guard valid(r), let box = bounds(r), box.minX.isFinite, box.maxX.isFinite,
              box.minY.isFinite, box.maxY.isFinite, box.height > 0 else { return nil }
        return box
    }

    private func lineEnd(_ r: NSRange) -> Int? {
        guard valid(r) else { return nil }
        let end = NSMaxRange(r)
        if r.length == 0 { return end }
        guard let last = character(end - 1), last.location >= r.location, NSMaxRange(last) == end,
              let value = string(last) else { return nil }
        // At a soft wrap the offset after the final space belongs to
        // the next visual line. Keep End on the line that was clicked.
        if value.first?.isNewline == true || (end < count && value == " ") { return last.location }
        return end
    }

    private func lineBox(_ r: NSRange) -> CGRect? {
        guard let end = lineEnd(r) else { return nil }
        if end == r.location { return rect(r) }
        return rect(NSRange(location: r.location, length: end - r.location))
    }

    func caretBox(_ index: Int) -> CGRect? {
        guard (0...count).contains(index) else { return nil }
        if let caret = rect(NSRange(location: index, length: 0)) {
            return CGRect(x: caret.minX, y: caret.minY, width: 0, height: caret.height)
        }
        guard let row = line(index), (0...count).contains(row), let r = span(row),
              valid(r), (r.location...NSMaxRange(r)).contains(index) else { return nil }
        if index < NSMaxRange(r), let next = character(index), next.location == index,
           let box = rect(next) {
            return CGRect(x: box.minX, y: box.minY, width: 0, height: box.height)
        }
        if index > r.location, let prev = character(index - 1), NSMaxRange(prev) == index,
           let box = rect(prev) {
            return CGRect(x: box.maxX, y: box.minY, width: 0, height: box.height)
        }
        return nil
    }

    private func position(_ point: CGPoint, in lineRange: NSRange? = nil) -> Int? {
        guard let hit = glyph(at: point), valid(hit), hit.length > 0,
              let r = character(hit.location), hit == r, let box = rect(r), box.width > 0,
              point.y >= box.minY, point.y <= box.maxY else { return nil }
        if let lineRange, !NSLocationInRange(r.location, lineRange) { return nil }
        return point.x < box.midX ? r.location : NSMaxRange(r)
    }

    func caret(at point: CGPoint) -> Int? {
        if count == 0 { return 0 }
        guard let hit = glyph(at: point), valid(hit) else { return nil }
        if hit.length > 0 { return position(point) }
        // TextEdit returned 0+0 for *both* kinds of empty space. Never
        // treat that as a hit on the first character.
        guard var last = line(count), (0...count).contains(last),
              var tail = span(last), valid(tail), NSMaxRange(tail) == count else { return nil }
        if tail.length == 0, lineBox(tail) == nil, last > 0 {
            last -= 1
            guard let prior = span(last), valid(prior), NSMaxRange(prior) == count else { return nil }
            tail = prior
        }
        guard let bottom = lineBox(tail) else { return nil }
        if point.y >= bottom.maxY { return count }
        var lo = 0, hi = last
        while lo <= hi {
            let mid = (lo + hi) / 2
            guard let r = span(mid), let box = lineBox(r) else { return nil }
            if point.y < box.minY { hi = mid - 1 }
            else if point.y >= box.maxY { lo = mid + 1 }
            else {
                if point.x <= box.minX { return r.location }
                guard point.x >= box.maxX || r.length == 0 || lineEnd(r) == r.location else { return nil }
                return lineEnd(r)
            }
        }
        return nil
    }

    private func vertical(_ index: Int, _ action: TextKey.Action) -> Int? {
        if count == 0 { return 0 }
        guard let row = line(index), (0...count).contains(row),
              let r = span(row), valid(r), (r.location...NSMaxRange(r)).contains(index) else { return nil }
        let next: Int
        switch action {
        case .home: return r.location
        case .end: return lineEnd(r)
        case .up:
            if row == 0 { return 0 }
            next = row - 1
        case .down:
            if line(count) == row { return count }
            next = row + 1
        default: return nil
        }
        guard (0...count).contains(next), let destination = span(next), valid(destination) else { return nil }
        if lineEnd(destination) == destination.location { return destination.location }
        guard let box = lineBox(destination), let x = r.length == 0 ? box.minX : caretBox(index)?.minX else { return nil }
        if x <= box.minX { return destination.location }
        if x >= box.maxX { return lineEnd(destination) }
        return position(CGPoint(x: x, y: box.midY), in: destination)
    }

    func change(_ key: TextKey, selection r: NSRange, anchor: Int?, multiline: Bool) -> TextChange? {
        guard valid(r) else { return nil }
        let end = NSMaxRange(r)
        let fixed = anchor == end ? end : r.location
        let moving = fixed == end ? r.location : end
        let destination: Int
        switch key.action {
        case .insert(let text): return TextChange(selection: r, replacement: text)
        case .newline: return multiline ? TextChange(selection: r, replacement: "\n") : nil
        case .tab: return multiline ? TextChange(selection: r, replacement: "\t") : nil
        case .all: return TextChange(selection: NSRange(location: 0, length: count), anchor: 0)
        case .erase(let back):
            if r.length > 0 { return TextChange(selection: r, replacement: "") }
            if back ? end == 0 : end == count { return TextChange(selection: r) }
            guard let part = character(back ? r.location - 1 : end),
                  back ? NSMaxRange(part) == end : part.location == end else { return nil }
            return TextChange(selection: part, replacement: "")
        case .left:
            if !key.shift && r.length > 0 { destination = r.location }
            else if moving == 0 { destination = 0 }
            else if let part = character(moving - 1), NSMaxRange(part) == moving { destination = part.location }
            else { return nil }
        case .right:
            if !key.shift && r.length > 0 { destination = end }
            else if moving == count { destination = count }
            else if let part = character(moving), part.location == moving { destination = NSMaxRange(part) }
            else { return nil }
        case .up, .down, .home, .end:
            guard let position = vertical(moving, key.action) else { return nil }
            destination = position
        }
        let base = key.shift ? fixed : destination
        return TextChange(selection: NSRange(location: min(base, destination), length: abs(base - destination)),
                          anchor: key.shift ? fixed : nil)
    }
}
