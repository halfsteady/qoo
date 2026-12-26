import AppKit
import SwiftUI

// Setup lives inside the home window. Only explicit host actions share.
struct PairView: View {
    @ObservedObject var model: PairSetup
    let state: HostState

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let site = model.site, !state.siteRows.isEmpty {
                ForEach(state.siteRows, id: \.self) { row in
                    switch row {
                    case .address: address(site)
                    case .actions:
                        HStack {
                            Link("Manage Macs on qoo", destination: site.approvalPage)
                            Spacer()
                            Button("Another Site") { model.reset(); model.address = "" }
                                .disabled(!state.canEditSite)
                            Button("Forget…") { model.requestForget() }
                                .disabled(!state.canEditSite)
                        }.buttonStyle(.link)
                    }
                }
            } else {
                if let site = model.site { address(site) }
                content.disabled(!state.idle)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func address(_ site: DoorSite) -> some View {
        Text(verbatim: site.origin).font(.headline).textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private var content: some View {
        switch model.step {
        case .edit:
            HStack {
                Text("Connect to qoo").font(.headline)
                Spacer()
                if !model.sites.isEmpty {
                    Menu("Saved Sites") {
                        ForEach(model.sites, id: \.origin) { site in
                            Button(site.origin) { model.review(site) }
                        }
                    }.fixedSize()
                }
            }
            Text("Copy the HTTPS address from Connect a Mac in qoo.").foregroundStyle(.secondary)
            HStack {
                TextField("https://qoo.example:6082", text: Binding(get: { model.address }, set: model.enter))
                    .textFieldStyle(.roundedBorder).autocorrectionDisabled()
                    .accessibilityLabel("qoo HTTPS address including port")
                    .onSubmit { model.review() }
                #if QOO_PREVIEW
                Button("Paste") {}.disabled(true)
                #else
                PasteButton(payloadType: String.self) { values in
                    if let value = values.first { model.enter(value) }
                }
                #endif
                Button("Review Site") { model.review() }.disabled(model.address.isEmpty)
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
        case .saved, .checkingSaved: EmptyView()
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
