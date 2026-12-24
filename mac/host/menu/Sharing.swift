import ApplicationServices
import CoreGraphics
import Foundation
import IOKit.pwr_mgt

// App mode accepts one viewer at a time until a local Stop. A picker
// selection belongs to just one connection.
@MainActor final class Sharing {
    enum Phase: String {
        case idle = "Not sharing"
        case starting = "Starting…"
        case waiting = "Waiting for one viewer"
        case connected = "Viewer connected"
        case choosing = "Choose a window on this Mac"
        case sharing = "Sharing one window"
        case stopping = "Stopping…"
    }

    private(set) var phase = Phase.idle
    private(set) var viewer: String?
    private(set) var selection: String?
    private(set) var problem: String?
    var changed: (() -> Void)?
    private var server: Server?
    private var apps: (any AppAccess)?
    var sharingApps: Bool { apps != nil }
    var screen = { ScreenState(CGSessionCopyCurrentDictionary() as? [String: Any]) }
    var trusted = { AXIsProcessTrusted() }
    private(set) var allowInput = false
    var canEnableInput: Bool { sharingApps && phase == .connected && viewer != nil }
    var inputStatus: InputStatus {
        guard canEnableInput, allowInput else { return .viewOnly }
        return trusted() ? .allowed : .forbidden
    }

    // Consent belongs to this connected viewer and is never persisted.
    func setAllowInput(_ on: Bool) {
        allowInput = on && canEnableInput && trusted()
        appsChanged()
    }

    private var cancelWait: DispatchSemaphore?

    // Off on every launch. Only a viewer that completed HELLO qualifies.
    private(set) var keepAwake = false
    private var releaseDisplay: (() -> Void)?
    var holdDisplay: () -> (() -> Void)? = {
        var id = IOPMAssertionID(0)
        let kind = kIOPMAssertionTypePreventUserIdleDisplaySleep as CFString
        let reason = "Qoo Mac Host has a connected viewer" as CFString
        guard IOPMAssertionCreateWithName(kind, IOPMAssertionLevel(kIOPMAssertionLevelOn),
                                          reason, &id) == kIOReturnSuccess else { return nil }
        return { IOPMAssertionRelease(id) }
    }

    func setKeepAwake(_ on: Bool) {
        keepAwake = on
        updateDisplay()
        changed?()
    }

    private func updateDisplay() {
        guard keepAwake, viewer != nil, phase != .stopping else {
            releaseDisplay?()
            releaseDisplay = nil
            return
        }
        if releaseDisplay == nil {
            releaseDisplay = holdDisplay()
            if releaseDisplay == nil {
                keepAwake = false
                problem = "Cannot keep the display awake"
            }
        }
    }

    // Viewer HELLO is a program label supplied by the other end. Keep it
    // on one line and separate from the verified local account.
    static func label(_ text: String) -> String {
        let excluded = CharacterSet.controlCharacters.union(.newlines)
        let safe = text.unicodeScalars.lazy.filter { !excluded.contains($0) }.prefix(64)
        let value = String(String.UnicodeScalarView(safe)).trimmingCharacters(in: .whitespaces)
        return value.isEmpty ? "Unknown" : value
    }

    func start(folder: String? = nil, apps: (any AppAccess)? = nil) {
        guard phase == .idle else { return }
        self.apps = apps
        listen(folder)
    }

    func appsChanged() {
        if sharingApps { server?.appsChanged() }
        changed?()
    }

    private func listen(_ folder: String?) {
        if sharingApps && screen() != .available {
            apps = nil
            phase = .idle
            problem = "Mac session unavailable"
            changed?()
            return
        }
        let cancel = DispatchSemaphore(value: 0)
        cancelWait = cancel
        problem = nil
        phase = .starting
        changed?()
        DispatchQueue.global(qos: .userInitiated).async { [self] in
            do {
                let local = try Local(folder: folder)
                try local.withViewer(cancelled: { cancel.wait(timeout: .now()) == .success }) {
                    DispatchQueue.main.async {
                        guard self.phase == .starting else { return }
                        self.phase = .waiting
                        self.changed?()
                    }
                } serve: { fd in
                    // The worker owns the socket and account lock until the
                    // last dispatch source retires. Never block the UI.
                    let done = DispatchSemaphore(value: 0)
                    DispatchQueue.main.async { self.serve(fd, done: done) }
                    done.wait()
                }
                DispatchQueue.main.async { self.finish(nil, folder: folder) }
            } catch {
                let message = String(describing: error)
                DispatchQueue.main.async { self.finish(message, folder: folder) }
            }
        }
    }

    private func serve(_ fd: Int32, done: DispatchSemaphore) {
        guard phase == .waiting else { done.signal(); return }
        let next = Server(socket: fd)
        server = next
        if let apps {
            let check = screen
            next.screen = check
            next.makeSession = { [weak self, weak next] writer in
                try AppSession(apps: apps, available: { check() == .available },
                               discard: { [weak next] in next?.discard(window: $0, revoked: $1) ?? false },
                               inputStatus: { [weak self] in self?.inputStatus ?? .viewOnly },
                               output: writer)
            }
        }
        next.event = { [weak self] event in
            guard let self, self.phase != .stopping else { return }
            switch event {
            case .hello(let name): self.viewer = Self.label(name)
            case .choosing: self.phase = .choosing
            case .inactive:
                self.allowInput = false
                self.phase = .stopping
                self.problem = "Mac session unavailable"
            case .sharing(let name, let id):
                self.selection = "\(Self.label(name)) · window \(id)"
                self.phase = .sharing
            }
            self.updateDisplay()
            self.changed?()
        }
        next.completed = { [weak self] code in
            if let self {
                self.allowInput = false
                self.viewer = nil
                self.updateDisplay()
                if code != 0, self.phase != .stopping { self.problem = "Viewer session ended" }
            }
            done.signal()
        }
        do {
            try next.start()
            phase = .connected
            changed?()
        } catch {
            problem = "Cannot start viewer session"
            done.signal()
        }
    }

    func stopListener() {
        if server == nil { stop() }
    }

    func stop() {
        guard phase != .idle && phase != .stopping else { return }
        phase = .stopping
        allowInput = false
        updateDisplay()
        cancelWait?.signal()
        server?.cancel()
        changed?()
    }

    private func finish(_ error: String?, folder: String?) {
        if let error, phase != .stopping { problem = error }
        allowInput = false
        viewer = nil
        updateDisplay()
        selection = nil
        server = nil
        cancelWait = nil
        if sharingApps && phase != .stopping && error == nil {
            listen(folder)
            return
        }
        apps = nil
        phase = .idle
        changed?()
    }
}
