import AppKit
@preconcurrency import ScreenCaptureKit

extension WindowCapture: WindowStream {}

struct WindowVisibility {
    static func admit(onScreen: Bool, alpha: Double, size: CGSize) -> Bool {
        onScreen && alpha > 0 && size.width > 1 && size.height > 1
    }

    static func sharing(_ raw: UInt32?) -> ListedWindow.Sharing {
        switch raw {
        case CGWindowSharingType.none.rawValue: return .none
        case CGWindowSharingType.readOnly.rawValue: return .readOnly
        case CGWindowSharingType.readWrite.rawValue: return .readWrite
        default: return .unknown
        }
    }

    static func title(_ title: String?, fallback: String) -> String {
        guard let title, !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return fallback }
        return title
    }

    // Ignore transient system layers (menus, tooltips, status items).
    static func warn(layer: Int) -> Bool {
        layer == CGWindowLevelForKey(.floatingWindow) || layer == CGWindowLevelForKey(.modalPanelWindow)
    }
}

@MainActor final class MacWindows: WindowSource {
    private let library: AppLibrary
    private var current = [UInt32: SCWindow]()
    private var owners = [WindowOwner: SharedApp]()

    private let capture: () -> Bool

    init(library: AppLibrary, capture: @escaping () -> Bool) {
        self.library = library
        self.capture = capture
    }

    var authorized: Bool { capture() }

    // Copy only pid and bundle data to the worker. SCWindow stays on main.
    private nonisolated static func owner(_ app: SharedApp, id: UInt32, pid: pid_t,
                                          cached: [WindowOwner: SharedApp] = [:]) -> WindowOwner? {
        guard !Task.isCancelled, let process = NSRunningApplication(processIdentifier: pid),
              !process.isTerminated, process.bundleIdentifier == app.bundle,
              let launch = process.launchDate else { return nil }
        let who = WindowOwner(app: id, pid: pid, launched: launch)
        // Only inventory may reuse a verification for this exact launch.
        if cached[who] == app { return who }
        guard process.bundleURL?.resolvingSymlinksInPath().path == app.path,
              app.matches(), app.matchesProcess(pid), !process.isTerminated else { return nil }
        return who
    }

    // Only retain visibility for windows owned by verified processes.
    private struct Visible {
        let pid: pid_t
        let sharing: ListedWindow.Sharing
    }

    private nonisolated static func visibleWindows(_ selected: [pid_t: WindowOwner]) throws -> [UInt32: Visible] {
        guard !selected.isEmpty else { return [:] }
        guard let rows = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as? [[String: Any]]
        else { throw VideoError("Cannot determine window visibility") }
        var visible = [UInt32: Visible]()
        for row in rows {
            guard let pid = row[kCGWindowOwnerPID as String] as? pid_t, selected[pid] != nil,
                  let id = row[kCGWindowNumber as String] as? UInt32,
                  let alpha = row[kCGWindowAlpha as String] as? Double,
                  let bounds = row[kCGWindowBounds as String] as? NSDictionary,
                  let frame = CGRect(dictionaryRepresentation: bounds),
                  WindowVisibility.admit(onScreen: true, alpha: alpha, size: frame.size) else { continue }
            let mode = WindowVisibility.sharing(row[kCGWindowSharingState as String] as? UInt32)
            visible[id] = Visible(pid: pid, sharing: mode)
        }
        return visible
    }

    func list(_ apps: [UInt32: SharedApp]) async throws -> (windows: [ListedWindow], omitted: Set<UInt32>) {
        try Task.checkCancellation()
        guard authorized else { throw VideoError("Screen Recording unavailable") }
        let watch = library.watch
        watch?.mark(.rows)
        let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
        try Task.checkCancellation()
        guard authorized else { throw VideoError("Screen Recording unavailable") }
        let candidates = content.applications.compactMap { process -> (pid_t, UInt32, SharedApp)? in
            guard let (id, choice) = apps.first(where: { $0.value.bundle == process.bundleIdentifier }),
                  library.enabled(choice) else { return nil }
            return (process.processID, id, choice)
        }
        let (selected, verified, visible, ax) = try await Task.detached(priority: .userInitiated) { [owners] in
            watch?.scan(.signature)
            var selected = [pid_t: WindowOwner]()
            var verified = [WindowOwner: SharedApp]()
            for (pid, id, choice) in candidates {
                guard let who = Self.owner(choice, id: id, pid: pid, cached: owners) else { continue }
                selected[pid] = who
                verified[who] = choice
            }
            watch?.scan(.rows)
            let visible = try Self.visibleWindows(selected)
            watch?.scan(.ax)
            return (selected, verified, visible, AXIsProcessTrusted())
        }.value
        try Task.checkCancellation()
        guard authorized else { throw VideoError("Screen Recording unavailable") }
        var found = [UInt32: SCWindow]()
        var rows = [ListedWindow]()
        var omitted = Set<UInt32>()
        var excluded = [ListedWindow]()
        for window in content.windows {
            guard let app = window.owningApplication, let who = selected[app.processID],
                  let choice = verified[who], app.bundleIdentifier == choice.bundle else { continue }
            let match = visible[window.windowID]
            let seen = window.isOnScreen && match?.pid == who.pid &&
                window.frame.width > 1 && window.frame.height > 1
            let info = WindowInfo(points: window.frame.size, title: "")
            var row = ListedWindow(number: window.windowID, owner: who, info: info, visible: seen,
                                   layer: window.windowLayer, onScreen: window.isOnScreen)
            if let match, match.pid == who.pid { row.sharing = match.sharing }
            guard window.windowLayer == 0, info.valid else {
                if seen && WindowVisibility.warn(layer: window.windowLayer) { omitted.insert(who.app) }
                row.excluded = window.windowLayer == 0 ? .invalid : .layer
                excluded.append(row)
                continue
            }
            let title = WindowVisibility.title(window.title, fallback: choice.name)
            row.info = WindowInfo(points: window.frame.size, title: title)
            found[window.windowID] = window
            rows.append(row)
        }
        // Optional read-only metadata for the selected processes. Keep app
        // messaging off the UI thread, and SCWindow objects on it.
        if !rows.isEmpty, ax {
            let pids = Set(rows.map { $0.owner.pid })
            let evidence = await withTaskGroup(of: [WindowEvidence].self) { group in
                for pid in pids { group.addTask { WindowEvidence.read(pid) } }
                var evidence = [WindowEvidence]()
                for await items in group { evidence += items }
                return evidence
            }
            try Task.checkCancellation()
            guard authorized else { throw VideoError("Screen Recording unavailable") }
            let before = rows
            let frames = found.mapValues(\.frame)
            // Distinguish an allowed lookup without usable frames from AX
            // being off. resolve replaces this for each observed process.
            for i in rows.indices { rows[i].ax = .unreadable }
            for (pid, items) in Dictionary(grouping: evidence, by: \.pid) {
                if let who = selected[pid], WindowEvidence.resolve(items, frames: frames, rows: &rows) {
                    omitted.insert(who.app)
                }
            }
            let resolved = Set(rows.map(\.number))
            for var row in before where !resolved.contains(row.number) {
                row.excluded = .ambiguous
                row.ax = .ambiguous
                excluded.append(row)
            }
        }
        owners = verified.filter { library.enabled($0.value) }
        rows.removeAll { owners[$0.owner] == nil }
        excluded.removeAll { owners[$0.owner] == nil }
        current = found
        return (rows + excluded, omitted)
    }

    private var approved = Set<WindowOwner>()
    func verifyAttachments(_ candidates: Set<WindowOwner>) async {
        approved = []
        guard !candidates.isEmpty else { return }
        let checking = owners.filter { candidates.contains($0.key) && library.enabled($0.value) }
        library.watch?.scan(.attach)
        let valid = await Task.detached(priority: .userInitiated) {
            Set(checking.compactMap { who, app in
                Self.owner(app, id: who.app, pid: who.pid) == who ? who : nil
            })
        }.value
        if !Task.isCancelled { approved = valid }
    }

    func attach(_ window: ListedWindow, session: WindowSession,
                failed: @escaping () -> Void) throws -> any WindowStream {
        library.watch?.mark(.attach)
        guard authorized, let selected = current[window.number], let app = owners[window.owner],
              selected.owningApplication?.processID == window.owner.pid,
              approved.contains(window.owner), library.enabled(app),
              let process = NSRunningApplication(processIdentifier: window.owner.pid),
              !process.isTerminated, process.launchDate == window.owner.launched
        else { throw VideoError("Window owner changed") }
        let filter = SCContentFilter(desktopIndependentWindow: selected)
        return WindowCapture(filter: filter, window: selected, session: session) { _ in failed() }
    }
}
