import AppKit
@preconcurrency import ScreenCaptureKit

// Only the local system picker supplies a capture filter. The list command
// is separate and never feeds window identifiers or titles into the viewer.
@MainActor func listWindows() async throws {
    guard CGPreflightScreenCaptureAccess() else {
        throw VideoError("Listing windows needs Screen Recording access. Use --stdio for the system picker.")
    }
    let content = try await SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)
    let rows = content.windows.compactMap { window -> [String: String]? in
        guard let app = window.owningApplication, window.windowLayer == 0 else { return nil }
        return ["app": app.applicationName, "bundle": app.bundleIdentifier,
                "title": window.title ?? "", "id": String(window.windowID)]
    }
    let data = try JSONSerialization.data(withJSONObject: rows, options: [.sortedKeys, .prettyPrinted])
    try FileHandle.standardOutput.write(contentsOf: data + Data([10]))
}

@MainActor final class Picker: NSObject, SCContentSharingPickerObserver {
    var selected: ((SCContentFilter, SCWindow) -> Void)?
    var cancelled: (() -> Void)?

    private var presented = false

    func dismiss() {
        guard presented else { return }
        presented = false
        selected = nil
        cancelled = nil
        SCContentSharingPicker.shared.remove(self)
        SCContentSharingPicker.shared.isActive = false
    }

    func present() {
        presented = true
        let picker = SCContentSharingPicker.shared
        var config = SCContentSharingPickerConfiguration()
        config.allowedPickerModes = [.singleWindow]
        config.allowsChangingSelectedContent = false
        picker.defaultConfiguration = config
        picker.add(self)
        picker.isActive = true
        picker.present(using: .window)
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker,
                                         didCancelFor stream: SCStream?) {
        Task { @MainActor in self.cancelled?() }
    }

    nonisolated func contentSharingPickerStartDidFailWithError(_ error: Error) {
        Task { @MainActor in self.cancelled?() }
    }

    nonisolated func contentSharingPicker(_ picker: SCContentSharingPicker,
                                         didUpdateWith filter: SCContentFilter, for stream: SCStream?) {
        Task { @MainActor in
            guard #available(macOS 15.2, *), filter.style == .window,
                  filter.includedWindows.count == 1, let window = filter.includedWindows.first,
                  window.owningApplication != nil else {
                self.cancelled?()
                return
            }
            self.selected?(filter, window)
        }
    }
}
