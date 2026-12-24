import ApplicationServices
import Foundation

// AX supplies the relationship. Exact, unique bounds only identify the
// corresponding SCWindow in the same process. Never infer a relationship
// from proximity, ordering, title or time of appearance.
struct WindowEvidence: Sendable {
    let pid: pid_t
    let frame: CGRect
    let kind: Kind
    let parent: CGRect?

    // Never log raw strings supplied by the app. Only the existing
    // dialog, sheet and floating cases affect routing.
    enum Kind: String, Sendable {
        case unavailable, unreadable, unmatched, ambiguous
        case standard, dialog, sheet, floating, systemFloating, other, unknown

        static func subrole(_ value: String?) -> Self {
            switch value {
            case kAXStandardWindowSubrole: return .standard
            case kAXDialogSubrole, kAXSystemDialogSubrole: return .dialog
            case kAXFloatingWindowSubrole: return .floating
            case kAXSystemFloatingWindowSubrole: return .systemFloating
            case nil: return .unknown
            default: return .other
            }
        }

        var role: UInt8? {
            switch self {
            case .dialog, .sheet: return 1
            case .floating: return 5
            default: return nil
            }
        }
    }

    // Return true if something needed to stay local.
    static func resolve(_ evidence: [Self], frames: [UInt32: CGRect],
                        rows: inout [ListedWindow]) -> Bool {
        var rejected = Set<UInt32>()
        var missed = false
        let observed = Set(evidence.map(\.pid))
        var byFrame = [CGRect: [Int]]()
        for i in rows.indices where observed.contains(rows[i].owner.pid) {
            rows[i].ax = .unmatched
            if let frame = frames[rows[i].number] { byFrame[frame, default: []].append(i) }
        }
        for item in evidence {
            let matches = (byFrame[item.frame] ?? []).filter { rows[$0].owner.pid == item.pid }
            for i in matches {
                rows[i].ax = matches.count == 1 && rows[i].ax == .unmatched ? item.kind : .ambiguous
            }
            guard let role = item.kind.role else { continue }
            guard matches.count == 1, let index = matches.first else {
                for i in matches { rejected.insert(rows[i].number) }
                missed = true
                continue
            }
            let number = rows[index].number
            guard rows[index].role == 0 else {
                rejected.insert(number)
                continue
            }
            if let parent = item.parent {
                let bases = rows.filter { $0.owner == rows[index].owner && frames[$0.number] == parent }
                guard bases.count == 1, let base = bases.first, number != base.number else {
                    rejected.insert(number)
                    continue
                }
                rows[index].parent = base.number
                rows[index].info.offset = CGPoint(x: item.frame.minX - parent.minX, y: item.frame.minY - parent.minY)
            }
            rows[index].role = role
        }
        rows.removeAll { rejected.contains($0.number) }
        return missed || !rejected.isEmpty
    }

    static func read(_ pid: pid_t) -> [Self] {
        guard !Task.isCancelled else { return [] }
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, 0.1) == .success else { return [] }
        func value(_ element: AXUIElement, _ name: String) -> CFTypeRef? {
            guard !Task.isCancelled else { return nil }
            var result: CFTypeRef?
            guard AXUIElementCopyAttributeValue(element, name as CFString, &result) == .success else { return nil }
            return result
        }
        func elements(_ element: AXUIElement, _ name: String) -> [AXUIElement] {
            guard let list = value(element, name) as? [AnyObject] else { return [] }
            return list.compactMap { item in
                guard CFGetTypeID(item) == AXUIElementGetTypeID() else { return nil }
                let child = item as! AXUIElement
                var owner: pid_t = 0
                guard AXUIElementGetPid(child, &owner) == .success, owner == pid else { return nil }
                AXUIElementSetMessagingTimeout(child, 0.1)
                return child
            }
        }
        func frame(_ element: AXUIElement) -> CGRect? {
            var position = CGPoint.zero
            var size = CGSize.zero
            guard let p = value(element, kAXPositionAttribute), CFGetTypeID(p) == AXValueGetTypeID(),
                  let s = value(element, kAXSizeAttribute), CFGetTypeID(s) == AXValueGetTypeID(),
                  AXValueGetValue(p as! AXValue, .cgPoint, &position),
                  AXValueGetValue(s as! AXValue, .cgSize, &size) else { return nil }
            return CGRect(origin: position, size: size)
        }
        var result = [Self]()
        for window in elements(app, kAXWindowsAttribute) {
            guard let bounds = frame(window) else { continue }
            let kind = Kind.subrole(value(window, kAXSubroleAttribute) as? String)
            result.append(Self(pid: pid, frame: bounds, kind: kind, parent: nil))
            for child in elements(window, kAXChildrenAttribute) {
                guard value(child, kAXRoleAttribute) as? String == kAXSheetRole,
                      let parent = value(child, kAXWindowAttribute), CFEqual(parent, window),
                      let sheet = frame(child) else { continue }
                result.append(Self(pid: pid, frame: sheet, kind: .sheet, parent: bounds))
            }
        }
        return result
    }
}
