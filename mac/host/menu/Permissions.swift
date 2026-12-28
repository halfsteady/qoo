import AppKit
import ApplicationServices
import SwiftUI

// These answers are for guidance only. Sharing still verifies its own
// permissions and requires a separate local decision for each viewer.
struct AccessReport: Sendable, Equatable {
    let screen: Bool
    let control: Bool

    static func read() -> Self {
        Self(screen: CGPreflightScreenCaptureAccess(), control: AXIsProcessTrusted())
    }

    func status(_ kind: AccessKind, os: OperatingSystemVersion) -> String {
        if kind == .screen ? screen : control { return "On" }
        return kind == .control && Self.usesAppList(os) ? "Check" : "Needed"
    }

    static func controlTitle(_ os: OperatingSystemVersion) -> String {
        if os.majorVersion < 27 { return "Accessibility" }
        if os.majorVersion == 27 && os.minorVersion < 3 { return "Device Control and Data Access" }
        return "App control"
    }

    static func usesAppList(_ os: OperatingSystemVersion) -> Bool {
        os.majorVersion > 27 || (os.majorVersion == 27 && os.minorVersion >= 3)
    }
}

enum AccessKind {
    case screen, control
    func title(_ os: OperatingSystemVersion) -> String {
        self == .screen ? "Screen & System Audio Recording" : AccessReport.controlTitle(os)
    }
    func settings(_ os: OperatingSystemVersion) -> URL {
        let base = "x-apple.systempreferences:com.apple.preference.security"
        if self == .control && AccessReport.usesAppList(os) { return URL(string: base)! }
        return URL(string: base + (self == .screen ? "?Privacy_ScreenCapture" : "?Privacy_Accessibility"))!
    }
}

@MainActor final class PermissionGuide: NSObject, ObservableObject, NSWindowDelegate {
    @Published private(set) var report: AccessReport?
    @Published var showHelp = false
    @Published private(set) var checking = false
    @Published private(set) var selected: AccessKind?
    var changed: (() -> Void)?
    let os = ProcessInfo.processInfo.operatingSystemVersion
    private weak var window: NSWindow?
    private var panel: NSPanel?
    private var poll: Task<Void, Never>?
    private var build: BuildAccess?
    private var saved: Data?

    func beginTrackingBuild() {
        guard let running = BuildAccess.running else { return }
        saved = UserDefaults.standard.data(forKey: BuildAccess.key)
        build = BuildAccess(hash: running.hash, signer: running.signer, previous: saved)
        #if !QOO_PAIRING
        // This variant has no paired-share action.
        build?.acknowledge()
        #endif
        saveBaseline()
    }

    private func saveBaseline() {
        guard let record = build?.record, record != saved else { return }
        UserDefaults.standard.set(record, forKey: BuildAccess.key)
        saved = record
    }

    var pairingReminder: String? {
        guard build?.needsNotice == true else { return nil }
        return "After an update, macOS may ask Qoo Mac Host to use this saved pairing. Check the app and site before allowing access."
    }

    func confirmedShare() {
        build?.acknowledge()
        saveBaseline()
    }

    func changedSinceSuccess(_ kind: AccessKind) -> Bool {
        build?.changedSinceSuccess(kind) == true && granted(kind) == false
    }

    #if QOO_PREVIEW
    func preview(_ report: AccessReport?, build: BuildAccess? = nil) {
        self.report = report
        self.build = build
    }
    #endif

    func recheck() {
        guard !checking else { return }
        checking = true
        Task { [weak self] in
            let result = await Task.detached(priority: .utility) { AccessReport.read() }.value
            guard let self else { return }
            self.checking = false
            self.build?.observe(result)
            self.saveBaseline()
            if result.screen && result.control { self.showHelp = false }
            if self.report != result {
                self.report = result
                if self.changedSinceSuccess(.screen) || self.changedSinceSuccess(.control) { self.showHelp = true }
                self.changed?()
            }
            if let kind = self.selected, self.granted(kind) == true { self.hidePanel() }
        }
    }

    func granted(_ kind: AccessKind) -> Bool? {
        kind == .screen ? report?.screen : report?.control
    }

    func watch(_ window: NSWindow) {
        self.window = window
        startPolling()
    }

    private func startPolling() {
        recheck()
        guard poll == nil else { return }
        poll = Task { [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(2)) } catch { return }
                guard let self, !Task.isCancelled else { return }
                guard self.window?.isVisible == true else {
                    self.poll = nil
                    return
                }
                self.recheck()
            }
        }
    }

    func stopWatching() {
        if !changedSinceSuccess(.screen) && !changedSinceSuccess(.control) { showHelp = false }
        poll?.cancel()
        poll = nil
        hidePanel()
    }

    func windowWillClose(_ notification: Notification) { selected = nil }

    var advice: String {
        if AccessReport.usesAppList(os) && report?.control != true {
            return "Check TextEdit access in System & App Protection Override. Limited access may not show here."
        }
        return "Quit and reopen Qoo, then Recheck. If Settings already shows On, check this copy with Show in Finder."
    }

    private func hidePanel() {
        panel?.orderOut(nil)
        selected = nil
    }

    func open(_ kind: AccessKind) {
        // The anchor is a convenience. The panel also gives a manual path.
        if granted(kind) == true {
            hidePanel()
            NSWorkspace.shared.open(kind.settings(os))
            return
        }
        selected = kind
        if panel == nil {
            let floating = NSPanel(contentRect: .zero, styleMask: [.titled, .closable, .utilityWindow],
                                   backing: .buffered, defer: false)
            floating.title = "Qoo Mac Host"
            let content = NSHostingController(rootView: DropGuide(guide: self))
            content.sizingOptions = [.minSize, .maxSize, .preferredContentSize]
            floating.contentViewController = content
            floating.setContentSize(content.view.fittingSize)
            floating.isReleasedWhenClosed = false
            floating.hidesOnDeactivate = false
            floating.isFloatingPanel = true
            floating.delegate = self
            panel = floating
        }
        if let panel, let bounds = window?.screen?.visibleFrame {
            panel.setFrameTopLeftPoint(NSPoint(x: max(bounds.minX, bounds.maxX - panel.frame.width - 20),
                                               y: bounds.maxY - 36))
            panel.orderFrontRegardless()
        }
        NSWorkspace.shared.open(kind.settings(os))
    }
}

private struct DropGuide: View {
    @ObservedObject var guide: PermissionGuide
    var body: some View {
        let kind = guide.selected ?? .screen
        let choose = kind == .control && AccessReport.usesAppList(guide.os)
        return VStack(spacing: 12) {
            Text(choose ? "System & App Protection Override" : kind.title(guide.os))
                .font(.headline).multilineTextAlignment(.center)
            if choose {
                Text("In Privacy & Security, choose Qoo Mac Host and review access for TextEdit only.")
            } else {
                Image(nsImage: NSWorkspace.shared.icon(forFile: Bundle.main.bundlePath))
                    .resizable().frame(width: 56, height: 56)
                    .onDrag { NSItemProvider(object: Bundle.main.bundleURL as NSURL) }
                    .accessibilityLabel("Drag Qoo Mac Host")
                Text("Drag this app into the list and switch it on. If the list won’t take it, use + to add this copy.")
                Button("Show in Finder") {
                    NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL])
                }
            }
        }
        .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
        .padding(16).frame(width: 256)
    }
}
