import Foundation
import CoreGraphics

struct Page: TextLayout {
    let value: NSString
    var missing = false
    var partial = false
    var wrapped: [NSRange]?
    var count: Int { value.length }
    var lines: [NSRange] {
        if let wrapped { return wrapped }
        var start = 0, ranges = [NSRange]()
        for part in (value as String).components(separatedBy: "\n") {
            let length = min(count - start, part.utf16.count + 1)
            ranges.append(NSRange(location: start, length: length))
            start += length
        }
        return ranges
    }
    func line(_ index: Int) -> Int? { missing ? nil : lines.lastIndex { $0.location <= index } }
    func span(_ line: Int) -> NSRange? { lines.indices.contains(line) ? lines[line] : nil }
    func string(_ r: NSRange) -> String? { valid(r) ? value.substring(with: r) : nil }
    func glyph(_ i: Int) -> NSRange? {
        partial ? NSRange(location: i, length: 1) : value.rangeOfComposedCharacterSequence(at: i)
    }
    func glyph(at p: CGPoint) -> NSRange? {
        let none = NSRange(location: 0, length: 0)
        guard p.x >= 0 else { return none }
        guard let r = span(Int(p.y / 20)) else { return none }
        let i = r.location + Int(p.x / 10)
        guard NSLocationInRange(i, r), value.character(at: i) != 10 else { return none }
        return glyph(i)
    }
    func bounds(_ r: NSRange) -> CGRect? {
        guard let y = line(r.location) else { return nil }
        if r.length == 0 { return .zero }
        let width = value.character(at: NSMaxRange(r) - 1) == 10 ? 500 : r.length * 10
        return CGRect(x: (r.location - lines[y].location) * 10, y: y * 20, width: width, height: 20)
    }
}

@main struct TextNavigationTests {
    static func main() {
        checkSelectionGestures()
        var page = Page(value: "abcd\nxy\nwxyz")
        func key(_ code: UInt16, _ at: Int, shift: Bool = false, anchor: Int? = nil, length: Int = 0) -> TextChange? {
            page.change(TextKey(code, letter: 0, held: shift ? 1 : 0, text: "")!,
                        selection: NSRange(location: at, length: length), anchor: anchor, multiline: true)
        }
        precondition(page.caret(at: CGPoint(x: 12, y: 10)) == 1)
        precondition(page.caret(at: CGPoint(x: 18, y: 10)) == 2)
        precondition(page.caret(at: CGPoint(x: 100, y: 10)) == 4)
        precondition(page.caret(at: CGPoint(x: 100, y: 30)) == 7)
        precondition(page.caret(at: CGPoint(x: -5, y: 30)) == 5)
        precondition(page.caret(at: CGPoint(x: 5, y: 70)) == page.count)
        precondition(key(115, 6)?.selection.location == 5 && key(119, 6)?.selection.location == 7)
        precondition(key(125, 3)?.selection.location == 7 && key(126, 6)?.selection.location == 1)
        precondition(key(125, 1, shift: true)?.selection == NSRange(location: 1, length: 5))
        precondition(key(115, 6, shift: true)?.anchor == 6 && key(119, 6, shift: true)?.anchor == 6)
        page.missing = true
        precondition(page.caret(at: CGPoint(x: 100, y: 0)) == nil && key(125, 3) == nil)
        print("PASS glyph halves, trailing whitespace, below last line, missing evidence and line navigation")
        page = Page(value: "abcd ef", wrapped: [NSRange(location: 0, length: 5), NSRange(location: 5, length: 2)])
        precondition(key(119, 1)?.selection.location == 4 && key(119, 4)?.selection.location == 4)
        precondition(page.caret(at: CGPoint(x: 100, y: 10)) == 4)
        page = Page(value: "")
        precondition(page.caret(at: CGPoint(x: 80, y: 80)) == 0)
        page = Page(value: "ab\ncd\n")
        precondition(page.caret(at: CGPoint(x: 80, y: 10)) == 2)
        precondition(page.caret(at: CGPoint(x: 80, y: 50)) == 6)
        precondition(key(126, 1)?.selection.location == 0 && key(125, 4)?.selection.location == 6)
        precondition(key(126, 6)?.selection.location == 3)
        precondition(key(125, 6)?.selection.location == 6)
        for code: UInt16 in [51, 117, 123, 124] {
            let index = code == 51 || code == 123 ? 0 : page.count
            precondition(key(code, index) == TextChange(selection: NSRange(location: index, length: 0)))
        }
        precondition(key(48, 1)?.replacement == "\t" && TextKey(48, letter: 0, held: 1, text: "") == nil)
        print("PASS empty document, stretched newline, missing caret rectangle, boundary no-ops and Tab")
        for unit in ["é", "e\u{301}", "👍🏽"] {
            page = Page(value: ("a" + unit + "b") as NSString)
            let len = unit.utf16.count
            let r = NSRange(location: 1, length: len)
            precondition(key(51, 1 + len)?.selection == r && key(117, 1)?.selection == r)
            precondition(key(123, 1 + len, shift: true)?.selection == r)
            precondition(key(124, 1, shift: true, anchor: 1 + len, length: len)?.selection.length == 0)
            if len > 1 {
                page.partial = true
                precondition(key(51, 1 + len) == nil && key(124, 1) == nil)
            }
        }
        let newline = TextKey(36, letter: 0, held: 0, text: "")!
        let empty = NSRange(location: 0, length: 0)
        precondition(page.change(newline, selection: empty, anchor: nil, multiline: false) == nil)
        precondition(key(36, 1)?.replacement == "\n" && key(51, 0)?.replacement == nil)
        precondition(TextKey(7, letter: 120, held: 8, text: "") == nil)
        precondition(TextKey(0, letter: 97, held: 8, text: "") != nil)
        print("PASS whole UTF-16 edits, shift direction, shortcut refusal and single-line Return refusal")
    }
}
