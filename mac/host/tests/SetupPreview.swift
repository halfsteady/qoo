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
        for scheme in [ColorScheme.light, .dark] {
            let folder = URL(filePath: "build/preview/" + (scheme == .dark ? "dark" : "light"))
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            func snapshot<V: View>(_ name: String, _ content: V) throws {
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
                print(name, Int(view.bounds.width), Int(view.bounds.height))
            }
            let site = DoorSite("https://desktop.example:6082")!
            let long = DoorSite("https://" + String(repeating: String(repeating: "w", count: 60) + ".", count: 4) + "example:6082")!
            let saved = PairSetup.Step.saved("0123456789abcdef01234567")
            func pair(_ name: String, _ step: PairSetup.Step, origin: DoorSite?, address: String = "") throws {
                let device = origin == long ? String(repeating: "W", count: 64) : "Office Mac"
                let setup = PairSetup(store: UnusedStore(), computerName: device) { _ in fatalError() }
                setup.address = address
                setup.preview(step, site: origin)
                try snapshot(name, PairView(model: setup, close: {}, share: { _ in }))
            }
            try pair("address", .edit, origin: nil)
            try pair("address-long", .edit, origin: nil, address: long.origin)
            try pair("lookup", .looking, origin: site)
            try pair("review", .review, origin: site)
            try pair("review-long", .review, origin: long)
            try pair("connecting", .connecting, origin: site)
            try pair("code", .compare("012345"), origin: site)
            try pair("saving", .saving, origin: site)
            try pair("paired", saved, origin: site)
            try pair("paired-long", saved, origin: long)
            try pair("confirm-forget", .confirmForget("0123456789abcdef01234567"), origin: site)
            try pair("forgetting", .forgetting, origin: site)
            for issue in PairSetup.Issue.allCases {
                try pair("error-\(issue)", .failed(issue), origin: [.http, .address].contains(issue) ? nil : site)
            }
            for (name, screen, control) in [("needed", false, false), ("screen", true, false),
                                             ("control", false, true), ("granted", true, true)] {
                let guide = PermissionGuide()
                guide.preview(AccessReport(screen: screen, control: control))
                let content = AccessView(guide: guide)
                try snapshot("permissions-" + name, content)
                if name == "needed" || name == "screen" {
                    guide.backToPairing = {}
                    try snapshot("return-" + name, content)
                    guide.backToPairing = nil
                }
                if name == "needed" {
                    guide.showHelp = true
                    try snapshot("restart-help", content)
                }
            }
        }
        precondition(app.windows.isEmpty)
    }
}
