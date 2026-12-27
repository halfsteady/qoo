import AppKit
import SwiftUI

private struct UnusedStore: PairStore {
    func sites() async throws -> [DoorSite] { fatalError() }
    func identifier(for site: DoorSite) async throws -> String? { fatalError() }
    func add(_ pair: DevicePair) async throws { fatalError() }
    func load(_ site: DoorSite, id: String) async throws -> DevicePair { fatalError() }
    func forget(_ site: DoorSite, id: String) async throws { fatalError() }
}

// Render the same view bodies as the host. No window, event loop, Settings,
// permission check, browser, network request or Keychain implementation.
@main @MainActor struct SetupPreview {
    static func main() throws {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        let commands = HostCommands.menu()
        let paste = commands.item(withTitle: "Edit")?.submenu?.item(withTitle: "Paste")
        guard let paste, paste.action == #selector(NSText.paste(_:)), paste.target == nil,
              paste.keyEquivalent == "v", paste.keyEquivalentModifierMask == .command
        else { throw VideoError("Missing Paste command") }
        print("PASS Command-V resolves to paste: on the responder chain")
        let heights = (0...10).map { HostHome.size(apps: $0).height }
        precondition(heights[2] < heights[3] && heights[3] < heights[4] && heights[4] < heights[5])
        precondition(heights[5...].allSatisfy { $0 == heights[5] })
        let compact = HostHome.size(apps: 10, visibleHeight: 550)
        precondition(NSWindow.frameRect(forContentRect: CGRect(origin: .zero, size: compact),
                                        styleMask: HostHome.style).height <= 550)
        for scheme in [ColorScheme.light, .dark] {
            let folder = URL(filePath: "build/preview/" + (scheme == .dark ? "dark" : "light"))
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            func snapshot<V: View>(_ name: String, size: CGSize, _ content: V) throws {
                let view = NSHostingView(rootView: content
                    .background(Color(nsColor: .windowBackgroundColor))
                    .environment(\.colorScheme, scheme))
                view.appearance = NSAppearance(named: scheme == .dark ? .darkAqua : .aqua)
                view.setFrameSize(view.fittingSize)
                view.layoutSubtreeIfNeeded()
                guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds)
                else { throw VideoError("Cannot render \(name)") }
                view.cacheDisplay(in: view.bounds, to: bitmap)
                guard let png = bitmap.representation(using: .png, properties: [:]) else {
                    throw VideoError("Cannot encode \(name)")
                }
                try png.write(to: folder.appending(path: name + ".png"), options: .atomic)
                precondition(view.bounds.size == size)
                if name == "paired" || name.hasPrefix("apps-five") || name == "apps-ten" {
                    let frame = NSWindow.frameRect(forContentRect: view.bounds, styleMask: HostHome.style)
                    print(name, "outer height", frame.height)
                }
                print(name, Int(view.bounds.width), Int(view.bounds.height))
            }
            let site = DoorSite("https://desktop.example:6082")!
            let long = DoorSite("https://" + String(repeating: String(repeating: "w", count: 60) + ".", count: 4) + "example:6082")!
            let saved = PairSetup.Step.saved("0123456789abcdef01234567")
            func home(_ name: String, location: HostLocation? = nil, pair: PairSetup? = nil, count: Int = 2, phase: Sharing.Phase = .idle,
                      apps: Bool = false, ssh: Bool = false, screen: Bool = true, control: Bool = false,
                      typing: Bool = false, help: Bool = false, updated: Bool = false, retry: HostState.Retry? = nil, fault: String? = nil, height: CGFloat? = nil) throws {
                let guide = PermissionGuide()
                let report = AccessReport(screen: screen, control: control)
                let build = updated ? BuildAccess(hash: Data([2]), previous: Data([1, 3])) : nil
                guide.preview(report, build: build)
                guide.showHelp = help
                let model = HomeModel()
                let setup = pair ?? PairSetup(store: UnusedStore(), computerName: "Sample Mac") { _ in fatalError() }
                if pair == nil { setup.preview(saved, site: site) }
                model.setup = setup
                model.apps = (0..<count).map { index in
                    let title = index == 0 ? "TextEdit" : (index == 1 ? "Ghostty" : "Example \(index)")
                    return HomeModel.App(id: "example.\(index)", name: title, icon: nil, enabled: true, textEdit: index == 0)
                }
                var state = HostState(phase: phase, pairing: true, ssh: ssh, automatic: ssh,
                    sharingApps: apps, count: count, hasTextEdit: count > 0,
                    connected: phase == .connected, allowed: typing, fault: fault, access: report)
                if name.hasPrefix("update-") {
                    state.updatePage = site.approvalPage
                    state.warnAboutAccess = name != "update-signed"
                }
                state.retry = retry
                state.checkingSite = setup.checkingSite
                if let id = setup.savedID {
                    state.origin = setup.site?.origin
                    state.suffix = String(id.suffix(6))
                }
                model.state = state
                model.location = location
                var size = HostHome.size(apps: model.apps.count)
                if let height { size.height = height }
                if name.hasSuffix("-narrow") { size.width = 500 }
                try snapshot(name, size: size, HostHome(model: model, guide: guide).frame(width: size.width, height: size.height))
            }
            func pair(_ name: String, _ step: PairSetup.Step, origin: DoorSite?, address: String = "") throws {
                let device = origin == long ? String(repeating: "W", count: 64) : "Office Mac"
                let setup = PairSetup(store: UnusedStore(), computerName: device) { _ in fatalError() }
                setup.address = address
                setup.preview(step, site: origin)
                try home(name, pair: setup, count: 2)
            }
            try home("outside", location: .outside, screen: false)
            try home("outside-narrow", location: .outside, screen: false)
            try home("two-copies", location: .personal)
            try home("update-ready")
            try home("update-signed", phase: .sharing)
            try home("update-narrow", location: .outside, phase: .connected, apps: true, height: 420)
            try pair("address", .edit, origin: nil)
            try pair("address-long", .edit, origin: nil, address: long.origin)
            try pair("lookup", .looking, origin: site)
            try pair("review", .review, origin: site)
            try pair("review-long", .review, origin: long)
            try pair("connecting", .connecting, origin: site)
            try pair("code", .compare("012345"), origin: site)
            try pair("saving", .saving, origin: site)
            try pair("paired", saved, origin: site)
            try pair("paired-checking", .checkingSaved("0123456789abcdef01234567"), origin: site)
            try pair("paired-long", saved, origin: long)
            try pair("confirm-forget", .confirmForget("0123456789abcdef01234567"), origin: site)
            try pair("forgetting", .forgetting, origin: site)
            for issue in PairSetup.Issue.allCases {
                try pair("error-\(issue)", .failed(issue), origin: [.http, .address].contains(issue) ? nil : site)
            }
            for phase in Sharing.Phase.allCases {
                try home("window-\(phase)", phase: phase)
                try home("apps-\(phase)", phase: phase, apps: phase != .idle, control: true)
            }
            try home("ssh-launch", phase: .waiting, apps: true, ssh: true)
            try home("apps-five", count: 5)
            try home("apps-five-sharing", count: 5, phase: .connected, apps: true, control: true)
            try home("apps-six", count: 6)
            try home("apps-ten", count: 10)
            try home("apps-none", count: 0)
            try home("apps-typing", phase: .connected, apps: true, control: true, typing: true)
            try home("permissions-needed", screen: false)
            try home("restart-help", screen: false, help: true)
            try home("changed-build", screen: false, help: true, updated: true)
            try home("retry", retry: .one, fault: "Couldn’t read the saved pairing. Check Keychain, then choose Try Again.")
            try home("short", count: 10, height: 480)
            try home("failure", fault: "Check the Tailscale owner account and pairing on qoo.")
        }
        precondition(app.windows.isEmpty)
    }
}
