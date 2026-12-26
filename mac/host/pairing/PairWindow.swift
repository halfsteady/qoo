import AppKit
import SwiftUI
import SystemConfiguration

#if !QOO_PREVIEW
@MainActor final class PairWindow: NSObject, NSWindowDelegate {
    var progress: (TrialStage) -> Void = { _ in }
    var share: ((DoorSite, String, any PairStore, Bool) -> Bool)?
    private let store = LocalPairs()
    private lazy var setup = PairSetup(
        store: store, computerName: SCDynamicStoreCopyComputerName(nil, nil) as String?
    ) { _ = NSWorkspace.shared.open($0) }
    private var window: NSWindow?

    func show() {
        if window == nil {
            setup.progress = progress
            let view = PairView(model: setup, close: { [weak self] in self?.close() },
                                share: { [weak self] apps in self?.start(apps: apps) })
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
        if window?.isVisible != true { setup.discover() }
        NSApp.activate()
        window?.makeKeyAndOrderFront(nil)
    }

    func reviewing(_ site: DoorSite, id: String) -> Bool {
        window?.isVisible == true && setup.site == site && setup.step == .saved(id)
    }

    func close() { if window?.isVisible == true { window?.close() } }
    func windowWillClose(_ notification: Notification) { setup.reset() }

    private func start(apps: Bool) {
        guard let site = setup.site, case .saved(let id) = setup.step else { return }
        if share?(site, id, store, apps) == true { close() }
    }
}
#endif

struct PairView: View {
    @ObservedObject var model: PairSetup
    let close: () -> Void
    let share: (Bool) -> Void

    private var heading: (String, String) {
        switch model.step {
        case .edit: ("Pair with qoo", "link")
        case .review, .looking: ("Review this Mac", "desktopcomputer")
        case .connecting, .compare: ("Compare the codes", "number")
        case .saving: ("Saving this Mac", "key")
        case .saved: ("Paired", "checkmark.circle.fill")
        case .confirmForget, .forgetting: ("Forget this pairing?", "trash")
        case .failed(.forget): ("Couldn’t forget this Mac", "exclamationmark.triangle")
        case .failed: ("Pairing needs attention", "exclamationmark.triangle")
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 10) {
                Image(systemName: heading.1).font(.title2).foregroundStyle(Color.accentColor)
                    .accessibilityHidden(true)
                Text(heading.0).font(.title.bold()).accessibilityAddTraits(.isHeader)
                if case .saved(let id) = model.step {
                    Spacer()
                    Text("Mac ID · \(id.suffix(6))").monospacedDigit()
                }
            }
            if let site = model.site {
                Text(verbatim: site.origin).font(.headline).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel("qoo site, \(site.origin)")
            }
            content
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(24).frame(width: 500)
    }

    @ViewBuilder private var content: some View {
        switch model.step {
        case .edit:
            Text("Copy the HTTPS address from the qoo setup page. Pairing saves this Mac’s identity. Sharing starts only when you choose it.")
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("qoo site").font(.headline)
                    Spacer()
                    if !model.sites.isEmpty {
                        Menu("Saved Sites") {
                            ForEach(model.sites, id: \.origin) { site in
                                Button(site.origin) { model.review(site) }
                            }
                        }.fixedSize()
                    }
                    Button("Paste") {
                        if let text = NSPasteboard.general.string(forType: .string) { model.address = text }
                    }
                }
                TextField("qoo site", text: $model.address,
                          prompt: Text(verbatim: "https://computer.example:6082"), axis: .vertical)
                    .textFieldStyle(.roundedBorder).lineLimit(1...12)
                    .autocorrectionDisabled().accessibilityLabel("qoo HTTPS address including port")
                    .onSubmit { model.review() }
            }
            HStack {
                Button("Cancel", action: close).keyboardShortcut(.cancelAction)
                Spacer()
                Button("Review Site") { model.review() }.keyboardShortcut(.defaultAction)
            }
        case .review:
            Text("Check the site above. This name will appear on qoo when your browser opens to compare codes.")
            VStack(alignment: .leading, spacing: 6) {
                Text("Name for this Mac").font(.headline)
                TextField("Name for this Mac", text: $model.device, axis: .vertical)
                    .textFieldStyle(.roundedBorder).lineLimit(1...5)
                    .autocorrectionDisabled().accessibilityLabel("Name for this Mac on qoo")
                    .onSubmit { model.pair() }
            }
            HStack {
                Button("Change Site") { model.reset() }.keyboardShortcut(.cancelAction)
                Spacer()
                Button("Get Pairing Code") { model.pair() }.keyboardShortcut(.defaultAction)
            }
        case .connecting, .looking:
            HStack {
                progress(model.step == .looking ? "Checking Keychain…" : "Contacting qoo…")
                Spacer()
                Button("Cancel") { model.reset() }.keyboardShortcut(.cancelAction)
            }
        case .compare(let code):
            Text(code).font(.system(size: 36, weight: .semibold, design: .monospaced))
                .tracking(5).frame(maxWidth: .infinity).padding(.vertical, 12)
                .background(.quaternary.opacity(0.45), in: RoundedRectangle(cornerRadius: 12))
                .accessibilityLabel("Pairing code, " + code.map(String.init).joined(separator: ", "))
            Text("Approve in your browser only if the site and all six digits match. Otherwise cancel. The code expires in two minutes.")
            HStack {
                Button("Cancel") { model.reset() }.keyboardShortcut(.cancelAction)
                Spacer()
                if let site = model.site {
                    Link("Open Approval Page", destination: site.approvalPage).keyboardShortcut("o")
                }
            }
        case .saving, .forgetting:
            progress(model.step == .saving ? "Saving to Keychain…" : "Forgetting this pairing…")
        case .saved:
            Text("Choose what to share, then open Apps → Mac windows in qoo. Anyone sharing that desktop may see your windows.")
            HStack {
                Button("Share One Window…") { share(false) }
                    .buttonStyle(.borderedProminent).keyboardShortcut("1")
                    .accessibilityHint("Connects to qoo. Choose one view-only window when the viewer arrives.")
                Button("Start App Sharing…") { share(true) }.keyboardShortcut("2")
                    .accessibilityHint("Review access to all windows of the selected apps.")
            }
            Text("One window is view only. App sharing guides you through setup and asks you to confirm the apps before sharing.")
            Divider()
            HStack {
                Button("Forget…") { model.requestForget() }
                    .accessibilityLabel("Review forgetting this pairing").keyboardShortcut("f", modifiers: [.command, .shift])
                if let site = model.site { Link("Manage Macs on qoo", destination: site.approvalPage).keyboardShortcut("o") }
                Spacer()
                Button("Another Site") { model.reset(); model.address = "" }.keyboardShortcut("n")
                Button("Done", action: close).keyboardShortcut(.cancelAction)
            }
        case .confirmForget(let id):
            Text("This removes Mac ID \(id.suffix(6)) from the local Keychain. To revoke the pairing on qoo, also remove the Mac on the site.")
            HStack {
                Button("Cancel") { model.cancelForget() }.keyboardShortcut(.cancelAction)
                Spacer()
                Button("Forget on This Mac", role: .destructive) { model.forget() }
                    .keyboardShortcut("f", modifiers: [.command, .option])
            }
        case .failed(let issue):
            Text(issue.rawValue).fixedSize(horizontal: false, vertical: true)
            HStack {
                if let site = model.site, [.busy, .save, .connection].contains(issue) {
                    Link("Manage Macs on qoo", destination: site.approvalPage).keyboardShortcut("o")
                }
                Spacer()
                Button("Back to Address") { model.reset() }.keyboardShortcut(.defaultAction)
            }
        }
    }

    private func progress(_ label: String) -> some View {
        HStack {
            ProgressView().controlSize(.small).accessibilityHidden(true)
            Text(label)
        }
    }
}
