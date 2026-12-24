import AppKit
import ApplicationServices

// One serial executor per connection. Neither the main queue nor the
// capture pipeline waits for another app's Accessibility responses.
actor TextEditDriver: DocumentDriver {
    func inspect(_ target: InputWindow, trace: TypingTrace) throws {
        trace.begin(.document)
        try AXDocument(target, deadline: .now + .seconds(2)).checkTyping(trace: trace)
    }

    func perform(_ request: DocumentRequest, anchor: SelectionAnchor?) async throws -> DocumentResult {
        let document = try AXDocument(request.target, deadline: request.deadline)
        var result = try await document.apply(request.action.screenPoints(origin: document.frame.origin), anchor: anchor)
        result.caret = result.caret?.offsetBy(dx: -document.frame.minX, dy: -document.frame.minY)
        return result
    }
}

private struct Element: Equatable {
    let ref: AXUIElement
    let pid: pid_t

    static func == (lhs: Element, rhs: Element) -> Bool {
        lhs.pid == rhs.pid && CFEqual(lhs.ref, rhs.ref)
    }

    init?(_ raw: CFTypeRef?, pid: pid_t) {
        guard let raw, CFGetTypeID(raw) == AXUIElementGetTypeID() else { return nil }
        ref = raw as! AXUIElement
        self.pid = pid
        var owner: pid_t = 0
        guard AXUIElementGetPid(ref, &owner) == .success, owner == pid,
              AXUIElementSetMessagingTimeout(ref, 0.1) == .success else { return nil }
    }

    func get(_ key: String, _ parameter: CFTypeRef? = nil) -> CFTypeRef? {
        guard !Task.isCancelled else { return nil }
        var value: CFTypeRef?
        let status: AXError
        if let parameter {
            status = AXUIElementCopyParameterizedAttributeValue(ref, key as CFString, parameter, &value)
        } else {
            status = AXUIElementCopyAttributeValue(ref, key as CFString, &value)
        }
        return status == .success ? value : nil
    }

    // A missing attribute is different from a timeout, malformed value
    // or an element belonging to another process.
    func observed(_ name: String) throws -> Element? {
        guard !Task.isCancelled else { throw InputReason.cancelled }
        var value: CFTypeRef?
        switch AXUIElementCopyAttributeValue(ref, name as CFString, &value) {
        case .attributeUnsupported, .noValue: return nil
        case .success:
            guard let child = Element(value, pid: pid) else { throw InputReason.axread }
            return child
        default: throw InputReason.axread
        }
    }

    func child(_ name: String) -> Element? { Element(get(name), pid: pid) }

    func number(_ name: String, fallback: Double) -> Double? {
        var raw: CFTypeRef?
        let result = AXUIElementCopyAttributeValue(ref, name as CFString, &raw)
        switch result {
        case .success: return raw as? Double
        case .attributeUnsupported, .noValue: return fallback
        default: return nil
        }
    }

    func value<T>(_ name: String, _ type: AXValueType, _ initial: T, _ parameter: CFTypeRef? = nil) -> T? {
        guard let raw = get(name, parameter), CFGetTypeID(raw) == AXValueGetTypeID() else { return nil }
        var result = initial
        let ok = withUnsafeMutablePointer(to: &result) { AXValueGetValue(raw as! AXValue, type, $0) }
        return ok ? result : nil
    }

    var frame: CGRect? {
        guard let p = value(kAXPositionAttribute, .cgPoint, CGPoint.zero),
              let s = value(kAXSizeAttribute, .cgSize, CGSize.zero) else { return nil }
        return CGRect(origin: p, size: s)
    }

    var documentText: Bool {
        // No text, selection, character count or other control contents
        // until role and security metadata have been checked.
        guard get(kAXRoleAttribute) as? String == kAXTextAreaRole else { return false }
        var raw: CFTypeRef?
        switch AXUIElementCopyAttributeValue(ref, kAXSubroleAttribute as CFString, &raw) {
        case .attributeUnsupported, .noValue: return true
        case .success: return raw as? String == kAXUnknownSubrole
        default: return false
        }
    }
}

private func encoded(_ r: NSRange) -> AXValue? {
    var range = CFRange(location: r.location, length: r.length)
    return AXValueCreate(.cfRange, &range)
}

private struct AXPage: TextLayout {
    let field: Element
    let count: Int

    func range(_ key: String, _ arg: CFTypeRef? = nil) -> NSRange? {
        guard let r = field.value(key, .cfRange, CFRange(), arg),
              (0...count).contains(r.location), (0...(count - r.location)).contains(r.length) else { return nil }
        return NSRange(location: r.location, length: r.length)
    }
    func string(_ r: NSRange) -> String? {
        guard valid(r), r.length <= 128, let arg = encoded(r) else { return nil }
        return field.get(kAXStringForRangeParameterizedAttribute, arg) as? String
    }
    func glyph(_ index: Int) -> NSRange? {
        range(kAXRangeForIndexParameterizedAttribute, NSNumber(value: index))
    }
    func glyph(at point: CGPoint) -> NSRange? {
        var p = point
        guard let arg = AXValueCreate(.cgPoint, &p) else { return nil }
        return range(kAXRangeForPositionParameterizedAttribute, arg)
    }
    func bounds(_ r: NSRange) -> CGRect? {
        guard let arg = encoded(r) else { return nil }
        return field.value(kAXBoundsForRangeParameterizedAttribute, .cgRect, CGRect.zero, arg)
    }
    func line(_ index: Int) -> Int? {
        field.get(kAXLineForIndexParameterizedAttribute, NSNumber(value: index)) as? Int
    }
    func span(_ line: Int) -> NSRange? {
        range(kAXRangeForLineParameterizedAttribute, NSNumber(value: line))
    }
}

private struct AXDocument: DocumentTree {
    let target: InputWindow
    let deadline: ContinuousClock.Instant
    let application: Element
    let window: Element
    let frame: CGRect

    init(_ target: InputWindow, deadline: ContinuousClock.Instant) throws {
        self.target = target
        self.deadline = deadline
        let pid = target.owner.pid
        frame = try Self.check(target, deadline)
        guard let app = Element(AXUIElementCreateApplication(pid), pid: pid) else { throw InputReason.axapp }
        application = app
        window = try Self.uniqueWindow(app, frame: frame)
    }

    private static func uniqueWindow(_ app: Element, frame: CGRect) throws -> Element {
        guard let rows = app.get(kAXWindowsAttribute) as? [AnyObject], rows.count <= 128
        else { throw InputReason.axwindows }
        var match: Element?
        for raw in rows {
            guard let candidate = Element(raw, pid: app.pid), let bounds = candidate.frame
            else { throw InputReason.axframe }
            if bounds == frame {
                guard match == nil else { throw InputReason.axtwin }
                guard candidate.get(kAXSubroleAttribute) as? String == kAXStandardWindowSubrole
                else { throw InputReason.subrole }
                guard candidate.get(kAXMinimizedAttribute) as? Bool == false else { throw InputReason.minimized }
                match = candidate
            }
        }
        guard let match else { throw InputReason.axmatch }
        return match
    }

    private static func check(_ target: InputWindow, _ deadline: ContinuousClock.Instant) throws -> CGRect {
        let owner = target.owner
        guard !Task.isCancelled else { throw InputReason.cancelled }
        guard ContinuousClock.now < deadline else { throw InputReason.timeout }
        guard AXIsProcessTrusted() else { throw InputReason.accessibility }
        guard CGPreflightScreenCaptureAccess() else { throw InputReason.capture }
        guard ScreenState(CGSessionCopyCurrentDictionary() as? [String: Any]) == .available
        else { throw InputReason.session }
        guard InputWindow.eligible(target.app) else { throw InputReason.scope }
        guard let running = NSRunningApplication(processIdentifier: owner.pid), !running.isTerminated
        else { throw InputReason.process }
        guard running.bundleIdentifier == target.app.bundle else { throw InputReason.bundle }
        guard running.bundleURL?.resolvingSymlinksInPath().path == target.app.path else { throw InputReason.path }
        guard running.launchDate == owner.launched else { throw InputReason.launch }
        guard target.app.matchesProcess(owner.pid) else { throw InputReason.signature }
        guard let front = NSWorkspace.shared.frontmostApplication else { throw InputReason.nofront }
        guard front.processIdentifier != owner.pid else { throw InputReason.front }
        guard !running.isActive else { throw InputReason.active }
        guard let rows = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as? [[String: Any]]
        else { throw InputReason.inventory }
        var frames = [UInt32: CGRect]()
        for row in rows where row[kCGWindowOwnerPID as String] as? pid_t == owner.pid &&
                               row[kCGWindowLayer as String] as? Int == 0 {
            guard let id = row[kCGWindowNumber as String] as? UInt32,
                  let bounds = row[kCGWindowBounds as String] as? NSDictionary,
                  let frame = CGRect(dictionaryRepresentation: bounds) else { throw InputReason.bounds }
            frames[id] = frame
        }
        guard let frame = frames[target.number] else { throw InputReason.offscreen }
        guard frames.values.filter({ $0 == frame }).count == 1 else { throw InputReason.twin }
        guard frame.size == target.size else { throw InputReason.size }
        return frame
    }

    func sheetFree() throws -> Bool {
        guard let children = window.get(kAXChildrenAttribute) as? [AnyObject],
              children.count <= 256 else { throw InputReason.children }
        return try children.allSatisfy { raw in
            guard let node = Element(raw, pid: window.pid),
                  let role = node.get(kAXRoleAttribute) as? String else { throw InputReason.children }
            return role != kAXSheetRole
        }
    }

    func validateWindow() throws {
        let same: Bool
        do { same = try Self.uniqueWindow(application, frame: frame) == window }
        catch { throw InputReason.changed }
        guard same, try Self.check(target, deadline) == frame
        else { throw InputReason.changed }
    }

    private func write(_ node: Element, _ name: String, _ value: CFTypeRef) throws {
        var allowed = DarwinBoolean(false)
        guard AXUIElementIsAttributeSettable(node.ref, name as CFString, &allowed) == .success, allowed.boolValue
        else { throw InputReason.readonly }
        guard node == window || windowOf(node) == window, try Self.check(target, deadline) == frame,
              !Task.isCancelled, ContinuousClock.now < deadline else { throw InputReason.changed }
        guard AXUIElementSetAttributeValue(node.ref, name as CFString, value) == .success
        else { throw InputReason.write }
    }

    func mainWindow() throws -> Element? { try application.observed(kAXMainWindowAttribute) }
    func focusedWindow() throws -> Element? { try application.observed(kAXFocusedWindowAttribute) }
    func focusedElement() throws -> Element? { try application.observed(kAXFocusedUIElementAttribute) }
    func windowOf(_ node: Element) -> Element? { node.child(kAXWindowAttribute) }
    func editable(_ node: Element) -> Bool { node.documentText }
    func canType(_ node: Element) -> Bool {
        [kAXSelectedTextRangeAttribute, kAXSelectedTextAttribute].allSatisfy { key in
            var allowed = DarwinBoolean(false)
            return AXUIElementIsAttributeSettable(node.ref, key as CFString, &allowed) == .success && allowed.boolValue
        }
    }
    func toggleState(_ node: Element) -> Bool? {
        guard let role = node.get(kAXRoleAttribute) as? String,
              role == kAXCheckBoxRole || role == kAXRadioButtonRole,
              node.get(kAXEnabledAttribute) as? Bool == true,
              let value = node.get(kAXValueAttribute) as? Int, value == 0 || value == 1 else { return nil }
        return value == 1
    }
    func radio(_ node: Element) -> Bool { node.get(kAXRoleAttribute) as? String == kAXRadioButtonRole }
    func press(_ node: Element) throws {
        guard windowOf(node) == window, toggleState(node) != nil, try Self.check(target, deadline) == frame,
              !Task.isCancelled else { throw InputReason.changed }
        guard AXUIElementPerformAction(node.ref, kAXPressAction as CFString) == .success
        else { throw InputReason.write }
    }
    func hit(_ point: CGPoint) -> Element? {
        guard frame.contains(point) else { return nil }
        var element: AXUIElement?
        guard AXUIElementCopyElementAtPosition(application.ref, Float(point.x), Float(point.y), &element) == .success
        else { return nil }
        return Element(element, pid: application.pid)
    }
    func setMain() throws { try write(window, kAXMainAttribute, kCFBooleanTrue) }
    func focus(_ node: Element) throws { try write(node, kAXFocusedAttribute, kCFBooleanTrue) }
    func layout(_ node: Element) -> AXPage? {
        guard node.documentText, let n = node.get(kAXNumberOfCharactersAttribute) as? Int,
              (0...Int(Int32.max)).contains(n) else { return nil }
        return AXPage(field: node, count: n)
    }
    func selection(_ node: Element) -> NSRange? { layout(node)?.range(kAXSelectedTextRangeAttribute) }
    func select(_ node: Element, _ range: NSRange) throws {
        guard let value = encoded(range) else { throw InputReason.write }
        try write(node, kAXSelectedTextRangeAttribute, value)
    }
    func replace(_ node: Element, _ text: String) throws {
        try write(node, kAXSelectedTextAttribute, text as CFString)
    }
    func viewport(_ node: Element) -> (frame: CGRect, document: Double)? {
        guard let area = node.child(kAXParentAttribute), area.get(kAXRoleAttribute) as? String == kAXScrollAreaRole,
              windowOf(area) == window, let document = node.frame, let viewport = area.frame else { return nil }
        return (viewport, document.height)
    }
    func verticalBar(_ node: Element) -> (Element, VerticalBar)? {
        guard let area = node.child(kAXParentAttribute), area.get(kAXRoleAttribute) as? String == kAXScrollAreaRole,
              windowOf(area) == window, let bar = area.child(kAXVerticalScrollBarAttribute),
              bar.get(kAXRoleAttribute) as? String == kAXScrollBarRole,
              let document = node.frame, let viewport = area.frame, let value = barValue(bar),
              let low = bar.number(kAXMinValueAttribute, fallback: 0),
              let high = bar.number(kAXMaxValueAttribute, fallback: 1) else { return nil }
        return (bar, VerticalBar(value: value, low: low, high: high, document: document.height, viewport: viewport.height))
    }
    func setValue(_ bar: Element, _ value: Double) throws { try write(bar, kAXValueAttribute, NSNumber(value: value)) }
    func barValue(_ bar: Element) -> Double? { bar.get(kAXValueAttribute) as? Double }
}
