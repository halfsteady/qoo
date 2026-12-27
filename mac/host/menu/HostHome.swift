import AppKit
import SwiftUI

enum HostLocation: String {
    case outside = "This copy is outside Applications. Move it there and open it again."
    case personal = "Two copies. Running from ~/Applications."
    case shared = "Two copies. Running from /Applications."

    // Inspect only the two normal install paths. Never search the disk
    // or infer a download path from a temporary Gatekeeper location.
    static func hint(running: URL, home: URL, matches: (URL) -> Bool) -> Self? {
        let path = running.standardizedFileURL.pathComponents
        let personal = home.appending(path: "Applications", directoryHint: .isDirectory).standardizedFileURL
        let shared = URL(filePath: "/Applications", directoryHint: .isDirectory)
        let app = "Qoo Mac Host.app"
        if path.starts(with: personal.pathComponents) {
            return matches(shared.appending(path: app)) ? .personal : nil
        }
        if path.starts(with: shared.pathComponents) {
            return matches(personal.appending(path: app)) ? .shared : nil
        }
        return .outside
    }
}

@MainActor final class HomeModel: ObservableObject {
    struct App: Identifiable {
        let id: String
        let name: String
        let icon: NSImage?
        let enabled: Bool
        let textEdit: Bool
    }

    enum Action { case one, apps, stop, add, forget, toggle(String), input }
    @Published var state = HostState()
    @Published var apps = [App]()
    @Published var location: HostLocation?
    var action: (Action) -> Void = { _ in }
    #if QOO_PAIRING || QOO_PREVIEW
    var setup: PairSetup?
    #endif
}

struct HostHome: View {
    static let style: NSWindow.StyleMask = [.titled, .closable, .miniaturizable, .resizable]
    private static let rowHeight: CGFloat = 42
    private static let maxRows = 5

    // Use the full saved list, including disabled apps. Sharing and access
    // changes must never resize the window.
    static func size(apps: Int, visibleHeight: CGFloat? = nil) -> CGSize {
        let rows = min(maxRows, max(2, apps))
        var height = 578 + CGFloat(rows) * rowHeight
        if let visibleHeight {
            let titleBar = NSWindow.frameRect(forContentRect: .zero, styleMask: style).height
            height = min(height, max(420, visibleHeight - titleBar - 16))
        }
        return CGSize(width: 560, height: height)
    }

    @ObservedObject var model: HomeModel
    @ObservedObject var guide: PermissionGuide
    private var state: HostState { model.state }
    private let gap: CGFloat = 10

    var body: some View {
        VStack(spacing: 0) {
            header.padding(.horizontal, 20).padding(.vertical, 14)
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: gap) {
                    if let location = model.location {
                        HStack(spacing: 8) {
                            ViewThatFits(in: .horizontal) {
                                HStack {
                                    Image(systemName: "folder").foregroundStyle(.secondary).accessibilityHidden(true)
                                    Text(location.rawValue)
                                }
                                Text(location.rawValue).lineLimit(1).minimumScaleFactor(0.88)
                            }
                            .font(.callout)
                            Spacer(minLength: 0)
                            Button("Show in Finder") {
                                NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL])
                            }.buttonStyle(.link).fixedSize()
                        }
                    }
                    #if QOO_PAIRING || QOO_PREVIEW
                    if let setup = model.setup { PairView(model: setup, state: state) }
                    #endif
                    ForEach(state.sections, id: \.self) { section in
                        switch section {
                        case .state: EmptyView() // pinned above the scroll area
                        case .share: group("Share") { share }
                        case .apps: group("Apps", hint: model.apps.count > Self.maxRows ? "Scroll for all \(model.apps.count) apps" : nil) { choices }
                        case .typing: group("Typing and clicking") { typing }
                        case .access: access
                        }
                    }
                }
                .padding(.horizontal, 20).padding(.vertical, 14)
            }
            if let page = state.updatePage {
                Divider()
                HStack(spacing: 8) {
                    Text("A newer version is ready.")
                    if state.warnAboutAccess {
                        Text("macOS may ask for access again.").foregroundStyle(.secondary)
                    }
                    Spacer(minLength: 0)
                    Link("Get It…", destination: page).fixedSize().help("Open the paired site in your browser")
                }
                .font(.callout)
                .padding(.horizontal, 20).padding(.vertical, 10)
            }
        }
        .background(Color(nsColor: .windowBackgroundColor))
    }

    private var header: some View {
        HStack(spacing: 12) {
            Image(systemName: state.fault != nil ? "exclamationmark.triangle.fill" :
                    (state.idle ? "macwindow" : "rectangle.inset.filled.and.person.filled"))
                .font(.system(size: 22, weight: .medium))
                .foregroundStyle(state.fault != nil ? Color.orange : (state.idle ? Color.secondary : .green))
                .frame(width: 36, height: 36).background(.quaternary, in: Circle()).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(state.title).font(.title2.bold()).accessibilityAddTraits(.isHeader)
                Text(verbatim: state.detail).foregroundStyle(.secondary).lineLimit(2, reservesSpace: true)
                    .truncationMode(.middle).help(state.detail).textSelection(.enabled)
            }
            Spacer(minLength: 4)
            Button("Stop Sharing", role: .destructive) { model.action(.stop) }
                .disabled(!state.canStop).fixedSize()
        }
    }

    private func group<Content: View>(_ title: String, hint: String? = nil, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text(title).font(.headline).accessibilityAddTraits(.isHeader)
                if let hint {
                    Spacer()
                    Label(hint, systemImage: "arrow.up.arrow.down").font(.callout).foregroundStyle(.secondary)
                }
            }
            card(content)
        }
    }

    private func card<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        VStack(spacing: 0) { content() }
            .frame(maxWidth: .infinity)
            .background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 10))
            .overlay(RoundedRectangle(cornerRadius: 10).stroke(.quaternary, lineWidth: 1))
    }

    private func row<Right: View>(_ symbol: String, _ title: String, _ reason: String,
                                  @ViewBuilder right: () -> Right) -> some View {
        HStack(spacing: 10) {
            Image(systemName: symbol).font(.title3).foregroundStyle(Color.accentColor)
                .frame(width: 24).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).fontWeight(.medium)
                Text(reason).font(.callout).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 2)
            right().fixedSize()
        }
        .padding(.horizontal, 12).padding(.vertical, 8)
    }

    @ViewBuilder private var share: some View {
        row("macwindow", "One window", state.oneReason) {
            Button(state.retry == .one ? "Try Again" : "Choose…") { model.action(.one) }.disabled(!state.canStart)
                .accessibilityLabel(state.retry == .one ? "Try Sharing One Window Again" : "Share One Window").help(state.oneReason)
        }
        Divider().padding(.leading, 46)
        row("square.grid.2x2", "My apps", state.appsReason) {
            Button(state.retry == .apps ? "Try Again" : "Start") { model.action(.apps) }.buttonStyle(.borderedProminent)
                .disabled(!state.canStartApps).accessibilityLabel(state.retry == .apps ? "Try Sharing My Apps Again" : "Share My Apps").help(state.appsReason)
        }
    }

    @ViewBuilder private var choices: some View {
        if model.apps.isEmpty {
            Text("Add the apps you want to share. You can change this list at any time.")
                .foregroundStyle(.secondary).frame(maxWidth: .infinity, alignment: .leading).padding(12)
        } else {
            ScrollView {
                VStack(spacing: 0) {
                    ForEach(model.apps) { app in
                        HStack(spacing: 10) {
                            if let icon = app.icon {
                                Image(nsImage: icon).resizable().frame(width: 24, height: 24)
                            } else {
                                Image(systemName: app.textEdit ? "doc.text" : "app").frame(width: 24)
                            }
                            Text(verbatim: app.name).lineLimit(1).truncationMode(.middle).help(app.id)
                            Spacer(minLength: 2)
                            Text(app.textEdit ? "Looking and typing" : "Looking only for now")
                                .font(.callout).foregroundStyle(app.textEdit ? Color.accentColor : .secondary)
                                .fixedSize()
                            Toggle(app.name, isOn: Binding(get: { app.enabled }, set: { _ in model.action(.toggle(app.id)) }))
                                .labelsHidden().toggleStyle(.switch).controlSize(.small)
                        }
                        .frame(height: Self.rowHeight).padding(.horizontal, 12)
                    }
                }
            }
            .scrollDisabled(model.apps.count <= Self.maxRows)
            .frame(height: CGFloat(min(model.apps.count, Self.maxRows)) * Self.rowHeight)
        }
        Divider()
        HStack {
            Button("Add Apps…", systemImage: "plus") { model.action(.add) }
            Spacer()
            Button("Forget Unchecked Apps") { model.action(.forget) }
                .disabled(!model.apps.contains { !$0.enabled })
        }.buttonStyle(.link).padding(.horizontal, 12).frame(height: 32)
    }

    private var typing: some View {
        row("keyboard", "Let qoo type and click", state.typingReason) {
            Toggle("Let qoo type and click", isOn: Binding(get: { state.allowed }, set: { _ in model.action(.input) }))
                .labelsHidden().toggleStyle(.switch).disabled(!state.allowed && !state.canType)
                .help(state.typingReason)
        }
    }

    private var access: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Text("Access on this Mac").font(.headline).accessibilityAddTraits(.isHeader)
                Spacer()
                Button(guide.showHelp ? "Hide Help" : "Already Enabled?") { guide.showHelp.toggle() }
                Button("Recheck") { guide.recheck() }.keyboardShortcut("r")
            }.buttonStyle(.link)
            card {
                permission(.screen, "To show app windows. Audio stays off.", "display")
                Divider().padding(.leading, 46)
                permission(.control, "Only for typing and clicking in TextEdit.", "hand.point.up.left")
            }
            if guide.showHelp {
                HStack {
                    Text(guide.advice).font(.callout).fixedSize(horizontal: false, vertical: true)
                    Spacer()
                    Button("Show in Finder") {
                        NSWorkspace.shared.activateFileViewerSelecting([Bundle.main.bundleURL])
                    }.buttonStyle(.link).fixedSize()
                }
            }
        }
    }

    private func permission(_ kind: AccessKind, _ reason: String, _ symbol: String) -> some View {
        let title = kind.title(guide.os)
        let granted = guide.granted(kind) == true
        var hint = reason
        if guide.granted(kind) == false && (guide.showHelp || guide.changedSinceSuccess(kind)) {
            if guide.changedSinceSuccess(kind) {
                hint = "Qoo has changed since this access last worked."
            } else if kind == .screen {
                hint = "This copy can’t use Screen Recording."
            } else {
                hint = AccessReport.usesAppList(guide.os) ? "Check access for TextEdit." : "This copy can’t control TextEdit."
            }
        }
        return row(symbol, title, hint) {
            Button { guide.open(kind) } label: {
                if granted { Label("On", systemImage: "checkmark.circle.fill").foregroundStyle(.green) }
                else { Text(guide.report == nil ? "Checking…" : "Set Up…") }
            }
            .disabled(guide.report == nil)
            .accessibilityLabel(title)
            .accessibilityValue(guide.report?.status(kind, os: guide.os) ?? "Checking")
            .help("Open Privacy & Security")
        }
    }
}
