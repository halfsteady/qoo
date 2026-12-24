import AppKit

// Fixture only. All identifiers, text and actions are constants of this
// executable. The child supplies layout, never an AX object or a PID.
extension Child {
    private var app: AXUIElement {
        let element = AXUIElementCreateApplication(process.processIdentifier)
        AXUIElementSetMessagingTimeout(element, 0.1)
        return element
    }

    private func attribute(_ hit: AXUIElement, _ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(hit, name as CFString, &value) == .success else { return nil }
        return value
    }

    private func own(_ element: AXUIElement) -> Bool {
        var owner: pid_t = 0
        guard process.isRunning, AXUIElementGetPid(element, &owner) == .success,
              owner == process.processIdentifier else { return false }
        AXUIElementSetMessagingTimeout(element, 0.15)
        return true
    }

    private func related(_ element: AXUIElement?, _ name: String) -> AXUIElement? {
        guard let element, let value = attribute(element, name),
              CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
        let target = value as! AXUIElement
        return own(target) ? target : nil
    }

    private func identifier(_ element: AXUIElement?) -> String? {
        guard let element else { return nil }
        return attribute(element, kAXIdentifierAttribute) as? String
    }

    // Only report the fixture's own labels. Window order is front to back.
    func snapshot(controller: UInt32) -> String {
        guard process.isRunning, windows.count == 2 else { return "unavailable" }
        func label(_ window: AXUIElement?) -> String {
            switch identifier(window) {
            case Control.first.windowID: return "main"
            case Control.other.windowID: return "other"
            default: return "-"
            }
        }
        let rows = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as? [[String: Any]]
        let order = rows?.compactMap { row -> String? in
            guard let n = row[kCGWindowNumber as String] as? UInt32 else { return nil }
            if n == controller { return "A" }
            if n == windows[0] { return "M" }
            if n == windows[1] { return "O" }
            return nil
        }.joined() ?? "-"
        let application = app
        let main = label(related(application, kAXMainWindowAttribute))
        let field = related(application, kAXFocusedUIElementAttribute)
        let owner = label(related(field, kAXWindowAttribute))
        let window = label(related(application, kAXFocusedWindowAttribute))
        return "\(order)/\(main)/\(window)/\(owner)"
    }

    private func window(of hit: AXUIElement, control: Control) -> AXUIElement? {
        let role: String
        switch control {
        case .first, .second, .other: role = kAXTextFieldRole
        case .text: role = kAXTextAreaRole
        case .scroll: role = kAXScrollBarRole
        case .normal: role = kAXButtonRole
        case .checkbox: role = kAXCheckBoxRole
        case .popup: role = kAXPopUpButtonRole
        }
        guard own(hit), identifier(hit) == control.identifier,
              attribute(hit, kAXRoleAttribute) as? String == role,
              let window = related(hit, kAXWindowAttribute), identifier(window) == control.windowID else { return nil }
        return window
    }

    func lookup(_ trial: Trial, at point: CGPoint) throws -> AXUIElement? {
        _ = try verify(trial, at: point)
        var hit: AXUIElement?
        guard AXUIElementCopyElementAtPosition(app, Float(point.x), Float(point.y), &hit) == .success else { return nil }
        // A scroll bar hit may land on its thumb.
        for _ in 0..<3 {
            guard let element = hit, own(element) else { return nil }
            if window(of: element, control: trial.control) != nil { return element }
            hit = related(element, kAXParentAttribute)
        }
        return nil
    }

    private func range(_ value: CFTypeRef?, count: Int = Trial.sample.utf16.count) -> CFRange? {
        guard let value, CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
        var result = CFRange()
        guard AXValueGetValue(value as! AXValue, .cfRange, &result),
              (0...count).contains(result.location), (0...(count - result.location)).contains(result.length)
        else { return nil }
        return result
    }

    private func character(_ hit: AXUIElement, _ point: CGPoint) -> CFRange? {
        var position = point
        guard let parameter = AXValueCreate(.cgPoint, &position) else { return nil }
        var value: CFTypeRef?
        guard AXUIElementCopyParameterizedAttributeValue(hit, kAXRangeForPositionParameterizedAttribute as CFString,
                                                        parameter, &value) == .success else { return nil }
        return range(value)
    }

    func accessibility(_ trial: Trial, hit: AXUIElement, sample: FixturePoint,
                       ready: () -> Bool) throws -> (String, Bool) {
        var details = [String]()
        func validated() throws -> AXUIElement {
            guard let target = window(of: hit, control: trial.control) else { throw ProbeFailure.stopped("AX target changed") }
            _ = try verify(trial, at: sample.point)
            guard ready() else { throw CancellationError() }
            return target
        }
        func write(_ name: String, _ value: CFTypeRef, on target: AXUIElement) throws -> Bool {
            var settable = DarwinBoolean(false)
            guard AXUIElementIsAttributeSettable(target, name as CFString, &settable) == .success,
                  settable.boolValue else { details.append("\(name) unavailable"); return false }
            let current = try validated()
            guard CFEqual(target, hit) || CFEqual(target, current) else { throw ProbeFailure.stopped("Window changed") }
            let status = AXUIElementSetAttributeValue(target, name as CFString, value)
            details.append("\(name)=\(status.rawValue)")
            return status == .success
        }
        func select(_ desired: CFRange, count: Int) throws -> Bool {
            var selection = desired
            guard let encoded = AXValueCreate(.cfRange, &selection),
                  try write(kAXSelectedTextRangeAttribute, encoded, on: hit),
                  let actual = range(attribute(hit, kAXSelectedTextRangeAttribute), count: count),
                  actual.location == desired.location, actual.length == desired.length else { return false }
            return true
        }
        if let edit = trial.edit {
            let count = edit.original.utf16.count
            guard let current = range(attribute(hit, kAXSelectedTextRangeAttribute), count: count),
                  current.location == edit.initial.location, current.length == edit.initial.length
            else { return ("initial selection unconfirmed", false) }
            var reported: NSRange?
            if let index = edit.index {
                var value: CFTypeRef?
                let status = AXUIElementCopyParameterizedAttributeValue(hit, kAXRangeForIndexParameterizedAttribute as CFString,
                                                                       NSNumber(value: index), &value)
                details.append("AXRangeForIndex(\(index))=\(status.rawValue)")
                guard status == .success, let r = range(value, count: count) else {
                    return (details.joined(separator: " ") + " no valid range", false)
                }
                reported = NSRange(location: r.location, length: r.length)
                details.append("reported=\(r.location)+\(r.length) expected=\(edit.span.location)+\(edit.span.length)")
            }
            guard let desired = edit.selection(for: reported) else {
                let partial = (reported?.length ?? 0) < edit.span.length
                return (details.joined(separator: " ") + (partial ? " partial character, skipped" : " wrong range, skipped"), false)
            }
            if desired != edit.initial {
                guard try select(CFRange(location: desired.location, length: desired.length), count: count)
                else { return (details.joined(separator: " ") + " selection unconfirmed", false) }
            }
            if let text = edit.replacement {
                let ok = try write(kAXSelectedTextAttribute, text as CFString, on: hit)
                return (details.joined(separator: " "), ok)
            }
            return (details.joined(separator: " "), true)
        }
        let success: Bool
        switch trial {
        case .press, .check, .menu, .raise:
            let target = try validated()
            let name = trial == .raise ? kAXRaiseAction : kAXPressAction
            let status = AXUIElementPerformAction(trial == .raise ? target : hit, name as CFString)
            if trial == .menu { menuStatus = status.rawValue }
            details.append("\(name)=\(status.rawValue)")
            success = status == .success
        case .makeMain:
            success = try write(kAXMainAttribute, kCFBooleanTrue, on: validated())
        case .focusSecond, .focusMain, .focusRaised:
            success = try write(kAXFocusedAttribute, kCFBooleanTrue, on: hit)
            let focused = attribute(hit, kAXFocusedAttribute) as? Bool
            details.append("readback=" + (focused.map(String.init) ?? "-"))
        case .scroll100, .scrollEnd:
            guard let goal = sample.scrollGoal(trial), let span = sample.scrollSpan,
                  let low = attribute(hit, kAXMinValueAttribute) as? Double,
                  let high = attribute(hit, kAXMaxValueAttribute) as? Double,
                  low.isFinite, high.isFinite, low < high, (high - low).isFinite else { return ("no scroll range", false) }
            let value = low + (goal / span) * (high - low)
            details.append("goal=\(goal) span=\(span)")
            success = try write(kAXValueAttribute, NSNumber(value: value), on: hit)
        case .insertFirst, .insertSecond, .insertOther, .replace, .unicodeUndo, .middle, .afterLast, .below, .twoWords:
            if trial.rangeTrial {
                guard let start = character(hit, sample.point) else { return ("no character range", false) }
                details.append("start=\(start.location)+\(start.length)")
                var selection = CFRange(location: start.location, length: 0)
                if trial == .twoWords {
                    guard let end = sample.end else { return ("no end point", false) }
                    _ = try verify(trial, at: end)
                    guard let last = character(hit, end), last.location >= start.location
                    else { return ("no end range", false) }
                    details.append("end=\(last.location)+\(last.length)")
                    selection.length = last.location + last.length - start.location
                }
                guard try select(selection, count: Trial.sample.utf16.count)
                else { return (details.joined(separator: " ") + " selection unconfirmed", false) }
            }
            success = try write(kAXSelectedTextAttribute, trial.insertion as CFString, on: hit)
        default: throw ProbeFailure.stopped("Not an AX trial")
        }
        return (details.joined(separator: " "), success)
    }
}
