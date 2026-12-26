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

    func showOnLaunch(first: Bool, usedControl: Bool) -> Bool {
        first || !screen || (usedControl && !control)
    }

    static func controlTitle(_ os: OperatingSystemVersion) -> String {
        if os.majorVersion < 27 { return "Accessibility" }
        if os.majorVersion == 27 && os.minorVersion < 3 { return "Device Control and Data Access" }
        return "TextEdit control"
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
    @Published private(set) var checking = false
    @Published private(set) var selected: AccessKind?
    var changed: (() -> Void)?
    let os = ProcessInfo.processInfo.operatingSystemVersion
    private var window: NSWindow?
    private var panel: NSPanel?
    private var poll: Task<Void, Never>?
    private var launching = false

    func start() {
        if !UserDefaults.standard.bool(forKey: "QooSetupSeen") { return show() }
        launching = true
        recheck()
    }

    func recheck() {
        guard !checking else { return }
        checking = true
        Task { [weak self] in
            let result = await Task.detached(priority: .utility) { AccessReport.read() }.value
            guard let self else { return }
            self.checking = false
            let defaults = UserDefaults.standard
            let previous = defaults.bool(forKey: "QooControlPreviouslyAvailable")
            if result.control != previous { defaults.set(result.control, forKey: "QooControlPreviouslyAvailable") }
            if self.report != result { self.report = result; self.changed?() }
            if let kind = self.selected, self.granted(kind) == true { self.hidePanel() }
            if self.launching {
                self.launching = false
                if result.showOnLaunch(first: false, usedControl: previous) {
                    self.show()
                }
            }
        }
    }

    func granted(_ kind: AccessKind) -> Bool? {
        kind == .screen ? report?.screen : report?.control
    }

    func show() {
        launching = false
        if window == nil {
            let view = AccessView(guide: self)
            let box = NSWindow(contentViewController: NSHostingController(rootView: view))
            box.title = "Qoo Mac Host"
            box.styleMask = [.titled, .closable]
            box.isReleasedWhenClosed = false
            box.delegate = self
            box.center()
            window = box
        }
        UserDefaults.standard.set(true, forKey: "QooSetupSeen")
        NSApp.activate()
        window?.makeKeyAndOrderFront(nil)
        recheck()
        guard poll == nil else { return }
        poll = Task { [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(for: .seconds(2)) } catch { return }
                guard let self, self.window?.isVisible == true else { return }
                self.recheck()
            }
        }
    }

    func windowDidBecomeKey(_ notification: Notification) { recheck() }

    func windowWillClose(_ notification: Notification) {
        if notification.object as? NSWindow === window {
            poll?.cancel()
            poll = nil
            hidePanel()
        } else { selected = nil }
    }

    func done() { window?.close() }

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
            floating.contentViewController = NSHostingController(rootView: DropGuide(guide: self))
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

private struct AccessView: View {
    @ObservedObject var guide: PermissionGuide

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Set up this Mac").font(.title.bold())
            Text("Choose a row to open Privacy & Security. You decide what to share.")
                .foregroundStyle(.secondary)
            VStack(spacing: 0) {
                row(.screen, "Show windows of checked apps. Audio stays off.", "macwindow")
                Divider().padding(.leading, 52)
                row(.control, "Optional for typing and clicking in TextEdit.", "keyboard")
            }
            .background(.quaternary.opacity(0.45), in: RoundedRectangle(cornerRadius: 12))
            Text(advice).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                .frame(minHeight: 60, alignment: .topLeading)
            HStack {
                if guide.checking { ProgressView().controlSize(.small) }
                Button("Recheck") { guide.recheck() }.disabled(guide.checking)
                Spacer()
                Button("Done") { guide.done() }.keyboardShortcut(.defaultAction)
            }
        }
        .padding(24).frame(width: 500)
    }

    private var advice: String {
        guard let result = guide.report else { return "Checking access for this copy of Qoo Mac Host…" }
        if result.screen && result.control {
            return "Both checks passed. Use Qoo in the menu bar to choose apps. Typing stays off until you allow it for a connected viewer."
        }
        if result.screen && AccessReport.usesAppList(guide.os) {
            return "View only is fine. For input, check access for TextEdit in System & App Protection Override. Limited access may not show here."
        }
        return "Already on in Settings? Quit and reopen Qoo Mac Host. If access is still off after an update, remove the old entry with − and add this copy."
    }

    private func row(_ kind: AccessKind, _ reason: String, _ icon: String) -> some View {
        let granted = guide.granted(kind)
        let status = granted == true ? "On" : granted == nil ? "Checking…" :
            (kind == .control && AccessReport.usesAppList(guide.os) ? "Check" : "Off")
        return Button { guide.open(kind) } label: {
            HStack(spacing: 12) {
                Image(systemName: icon).font(.title2).frame(width: 26).foregroundStyle(Color.accentColor)
                VStack(alignment: .leading, spacing: 4) {
                    Text(kind.title(guide.os)).font(.headline)
                    Text(reason).font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                if granted == true { Image(systemName: "checkmark.circle.fill").foregroundStyle(.green) }
                Text(status).fontWeight(.medium)
                Image(systemName: "chevron.right").font(.caption).foregroundStyle(.secondary)
            }.padding(14).contentShape(Rectangle())
        }.buttonStyle(.plain)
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

extension Sharing {
    func headline(chosen: Bool, access: AccessReport?) -> String {
        switch phase {
        case .idle:
            if !chosen { return "Choose Apps → Add Apps… to get started" }
            if access?.screen == false { return "Check screen access in Permissions…" }
            return "Not sharing · Choose Start App Sharing…"
        case .waiting: return "Waiting · Open Mac windows in qoo"
        case .connected where viewer == nil: return "Waiting for qoo to connect…"
        case .connected where sharingApps:
            if catalogExpired { return "Checking shared apps again…" }
            if access?.screen == false { return "Connected · Check screen access in Permissions" }
            if allowInput && access?.control == true { return "Connected · TextEdit input allowed" }
            return "Connected · View only"
        default: return phase.rawValue
        }
    }
}
