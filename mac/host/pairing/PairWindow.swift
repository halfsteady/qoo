import AppKit
import SwiftUI
import SystemConfiguration

@MainActor final class PairWindow: NSObject, NSWindowDelegate {
    private lazy var setup = PairSetup(
        store: LocalPairs(), computerName: SCDynamicStoreCopyComputerName(nil, nil) as String?
    ) { _ = NSWorkspace.shared.open($0) }
    private var window: NSWindow?

    func show() {
        if window == nil {
            let view = PairView(model: setup, close: { [weak self] in self?.close() },
                                confirm: { [weak self] in self?.confirmForget() })
            let controller = NSHostingController(rootView: view)
            controller.sizingOptions = [.minSize, .maxSize, .preferredContentSize]
            let box = NSWindow(contentViewController: controller)
            box.title = "Qoo Mac Host"
            box.styleMask = [.titled, .closable]
            box.isReleasedWhenClosed = false
            box.delegate = self
            box.center()
            window = box
        }
        NSApp.activate()
        window?.makeKeyAndOrderFront(nil)
    }

    func close() { window?.close() }
    func windowWillClose(_ notification: Notification) { setup.reset() }

    private func confirmForget() {
        guard let site = setup.site, case .saved(let id) = setup.step else { return }
        let alert = NSAlert()
        alert.messageText = "Forget this pairing on the Mac?"
        alert.informativeText = "\(site.origin) · \(id.suffix(6))\nRemove the matching entry on the qoo page separately."
        alert.addButton(withTitle: "Cancel")
        alert.addButton(withTitle: "Forget on This Mac")
        if alert.runModal() == .alertSecondButtonReturn && setup.site == site && setup.step == .saved(id) {
            setup.forget()
        }
    }
}

private struct PairView: View {
    @ObservedObject var model: PairSetup
    let close: () -> Void
    let confirm: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Pair with qoo").font(.title.bold())
            Text("Pairing saves this Mac’s identity. Sharing still uses SSH.").foregroundStyle(.secondary)
            if let site = model.site {
                Text(site.origin).font(.headline).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            switch model.step {
            case .edit:
                Text("Paste your qoo HTTPS address, including the port.")
                TextField("https://computer.example:6082", text: $model.address)
                    .textFieldStyle(.roundedBorder)
                HStack {
                    Button("Cancel", action: close)
                    Spacer()
                    Button("Review Site") { model.review() }.keyboardShortcut(.defaultAction)
                }
            case .review:
                Text("Check the site above before sending your Mac name. Your browser will open to compare codes.")
                TextField("Name for this Mac", text: $model.device).textFieldStyle(.roundedBorder)
                HStack {
                    Button("Change Site") { model.reset() }
                    Spacer()
                    Button("Get Pairing Code") { model.pair() }
                }
            case .connecting, .looking:
                ProgressView(model.step == .looking ? "Checking Keychain…" : "Contacting qoo…")
                Button("Cancel") { model.reset() }
            case .compare(let code):
                Text(code).font(.system(size: 36, weight: .semibold, design: .monospaced))
                    .frame(maxWidth: .infinity)
                Text("Approve in your browser only if the site and all six digits match. Otherwise cancel.")
                HStack {
                    Button("Cancel") { model.reset() }
                    Spacer()
                    if let site = model.site { Link("Open Approval Page", destination: site.approvalPage) }
                }
            case .saving, .forgetting:
                ProgressView(model.step == .saving ? "Saving to Keychain…" : "Forgetting this pairing…")
            case .saved(let id):
                Text("Paired · \(id.suffix(6))").font(.headline)
                Text("The pairing is stored in this Mac’s Keychain. To remove this Mac from qoo as well, remove its entry on the site.")
                if let site = model.site { Link("Manage Macs on qoo", destination: site.approvalPage) }
                HStack {
                    Button("Forget…", action: confirm)
                    Button("Another Site") { model.reset() }
                    Spacer()
                    Button("Done", action: close).keyboardShortcut(.defaultAction)
                }
            case .failed(let message):
                Text(message).fixedSize(horizontal: false, vertical: true)
                Button("Back") { model.reset() }
            }
        }.padding(24).frame(width: 476)
    }
}
