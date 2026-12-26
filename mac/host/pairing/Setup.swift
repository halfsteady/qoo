import Foundation
import Combine

protocol PairStore: Sendable {
    func sites() async throws -> [DoorSite]
    func identifier(for site: DoorSite) async throws -> String?
    func load(_ site: DoorSite, id: String) async throws -> DevicePair
    func add(_ pair: DevicePair) async throws
    func forget(_ site: DoorSite, id: String) async throws
}

// Only fixed milestones can cross into the trial log. Step and Phase can
// carry private data or user-facing text and must never be interpolated.
enum TrialStage: String {
    case launch, automaticSSH, review, requesting, comparing, saving, paired, setupFailed
    case starting, waiting, connected, picker, sharing, retrying, ended, shareFailed
}

@MainActor final class PairSetup: ObservableObject {
    enum Issue: String, CaseIterable {
        case http = "Set up HTTPS on qoo first, then paste the HTTPS address here."
        case address = "Use Copy on the qoo setup page. Paste the HTTPS address and port here without a page name or sign-in details."
        case lookup = "Couldn’t check the Keychain. Unlock your login keychain and review the site again. Nothing was sent."
        case save = "Couldn’t save to Keychain. Remove this Mac on the qoo page before trying again."
        case owner = "Sign in to Tailscale on this Mac with the qoo owner’s account."
        case busy = "Finish the pending request on qoo. If the Mac list is full, remove an unused Mac before trying again."
        case limited = "Wait at least a minute before another request."
        case declined = "The request was declined or expired. Review the site again to get a new code."
        case invalid = "Check the Mac name and the qoo site. Use 1–64 printable characters."
        case connection = "Couldn’t finish pairing. Check the HTTPS site. If you already approved, remove that entry before retrying."
        case forget = "Couldn’t remove the pairing. Unlock your login keychain, review this site again and choose Forget."
    }

    enum Step: Equatable {
        case edit, looking, review, connecting, compare(String), saving, saved(String), forgetting
        case failed(Issue), confirmForget(String), checkingSaved(String)
    }
    @Published private(set) var sites = [DoorSite]()
    @Published var address = ""
    @Published var device: String
    var changed: (() -> Void)?
    var progress: (TrialStage) -> Void = { _ in }
    @Published private(set) var step = Step.edit {
        didSet {
            changed?()
            switch step {
            case .looking, .checkingSaved: progress(.review)
            case .connecting: progress(.requesting)
            case .compare: progress(.comparing)
            case .saving: progress(.saving)
            case .saved: progress(.paired)
            case .failed: progress(.setupFailed)
            case .edit, .review, .confirmForget, .forgetting: break
            }
        }
    }
    private(set) var site: DoorSite?
    private let store: any PairStore
    private let open: (URL) -> Void
    private var task: Task<Void, Never>?

    init(store: any PairStore, computerName: String?, open: @escaping (URL) -> Void) {
        device = computerName.flatMap(DoorLink.deviceName) ?? "My Mac"
        self.store = store
        self.open = open
    }

    #if QOO_PREVIEW
    func preview(_ value: Step, site: DoorSite?) {
        self.site = site
        step = value
    }
    #endif

    var savedID: String? {
        switch step {
        case .saved(let id), .checkingSaved(let id): return id
        default: return nil
        }
    }

    var checkingSite: Bool {
        if case .checkingSaved = step { return true }
        return step == .looking
    }

    func cancelPending() {
        // Attribute lookups can finish with the window closed. They cannot
        // open a browser or start sharing, and the menu needs their result.
        if savedID == nil && !checkingSite { reset() }
    }

    func reset() {
        task?.cancel()
        task = nil
        site = nil
        step = .edit
    }

    func enter(_ text: String) {
        guard step == .edit else { return }
        let value = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard value.utf8.count <= DoorSite.addressLimit else { step = .failed(.address); return }
        address = value
    }

    func discover() {
        guard !checkingSite, step == .edit || savedID != nil else { return }
        let previous = site
        step = savedID.map(Step.checkingSaved) ?? .looking
        task = Task {
            do {
                let found = try await store.sites()
                guard !Task.isCancelled else { return }
                sites = found
                if let previous {
                    // Refresh the selected site after a share, including
                    // revocation. Never switch silently to a different site.
                    if found.contains(previous), let id = try await store.identifier(for: previous) {
                        if !Task.isCancelled { step = .saved(id) }
                        return
                    }
                    guard !Task.isCancelled else { return }
                    site = nil
                    step = .edit
                    return
                }
                step = .edit
                if found.count == 1, let only = found.first { review(only) }
            } catch {
                if !Task.isCancelled { step = .failed(.lookup) }
            }
        }
    }

    func review() {
        guard step == .edit else { return }
        if address.trimmingCharacters(in: .whitespacesAndNewlines).lowercased().hasPrefix("http://") {
            step = .failed(.http)
            return
        }
        guard let value = DoorSite(address) else {
            step = .failed(.address)
            return
        }
        review(value)
    }

    func review(_ value: DoorSite) {
        guard step == .edit else { return }
        site = value
        address = value.origin
        step = .looking
        task = Task {
            do {
                let existing = try await store.identifier(for: value)
                guard !Task.isCancelled else { return }
                step = existing.map(Step.saved) ?? .review
            } catch {
                if !Task.isCancelled { step = .failed(.lookup) }
            }
        }
    }

    private func display(_ offer: PairOffer) {
        guard !Task.isCancelled, step == .connecting, let site else { return }
        step = .compare(offer.code)
        open(site.approvalPage)
    }

    func pair() {
        guard step == .review, let site else { return }
        step = .connecting
        task = Task { [self, device] in
            do {
                let pair = try await DoorLink.pair(site: site, name: device) { [weak self] offer in
                    await self?.display(offer)
                }
                try Task.checkCancellation()
                guard case .compare = step else { return }
                step = .saving
                try await store.add(pair)
                if !Task.isCancelled {
                    if !sites.contains(site) { sites.append(site) }
                    step = .saved(pair.id)
                }
            } catch {
                guard !Task.isCancelled else { return }
                if step == .saving {
                    step = .failed(.save)
                    return
                }
                switch error {
                case DoorFailure.handshake(403): step = .failed(.owner)
                case DoorFailure.handshake(409): step = .failed(.busy)
                case DoorFailure.handshake(429): step = .failed(.limited)
                case DoorFailure.closed(1008): step = .failed(.declined)
                case DoorFailure.unexpected: step = .failed(.invalid)
                default: step = .failed(.connection)
                }
            }
        }
    }

    func requestForget() {
        if case .saved(let id) = step { step = .confirmForget(id) }
    }

    func cancelForget() {
        if case .confirmForget(let id) = step { step = .saved(id) }
    }

    func forget() {
        guard case .confirmForget(let id) = step, let site else { return }
        step = .forgetting
        task = Task {
            do {
                try await store.forget(site, id: id)
                if !Task.isCancelled {
                    sites.removeAll { $0 == site }
                    step = .review
                }
            } catch {
                if !Task.isCancelled { step = .failed(.forget) }
            }
        }
    }
}

// Synchronous chooser and confirmation can run nested event loops.
// Recheck the selected pairing each time control returns to the host.
// Opening the permission guide always ends this attempt to share.
@MainActor enum PairedApps {
    static func prepare(current: () -> Bool, checked: () -> Bool, choose: () -> Void,
                        screen: () -> Bool, permissions: () -> Void, confirm: () -> Bool) -> Bool {
        guard current() else { return false }
        if !checked() { choose() }
        guard current(), checked() else { return false }
        guard screen() else {
            permissions()
            return false
        }
        return confirm() && current()
    }
}
