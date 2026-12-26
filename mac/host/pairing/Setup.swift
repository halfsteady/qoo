import Foundation
import Combine

protocol PairStore: Sendable {
    func identifier(for site: DoorSite) async throws -> String?
    func load(_ site: DoorSite, id: String) async throws -> DevicePair
    func add(_ pair: DevicePair) async throws
    func forget(_ site: DoorSite, id: String) async throws
}

@MainActor final class PairSetup: ObservableObject {
    enum Step: Equatable {
        case edit, looking, review, connecting, compare(String), saving, saved(String), forgetting
        case failed(String)
    }
    @Published var address = ""
    @Published var device: String
    @Published private(set) var step = Step.edit
    private(set) var site: DoorSite?
    private let store: any PairStore
    private let open: (URL) -> Void
    private var task: Task<Void, Never>?

    init(store: any PairStore, computerName: String?, open: @escaping (URL) -> Void) {
        device = computerName.flatMap(DoorLink.deviceName) ?? "My Mac"
        self.store = store
        self.open = open
    }

    func reset() {
        task?.cancel()
        task = nil
        site = nil
        step = .edit
    }

    func review() {
        guard step == .edit else { return }
        if address.trimmingCharacters(in: .whitespacesAndNewlines).lowercased().hasPrefix("http://") {
            step = .failed("Set up HTTPS on qoo first, then paste the HTTPS address here.")
            return
        }
        guard let value = DoorSite(address) else {
            step = .failed("Enter the full HTTPS site and port without a page, query or sign-in details.")
            return
        }
        review(value)
    }

    func review(_ value: DoorSite) {
        guard step == .edit else { return }
        site = value
        step = .looking
        task = Task {
            do {
                let existing = try await store.identifier(for: value)
                guard !Task.isCancelled else { return }
                step = existing.map(Step.saved) ?? .review
            } catch {
                if !Task.isCancelled { step = .failed("Couldn’t check the local Keychain. No request was sent.") }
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
                if !Task.isCancelled { step = .saved(pair.id) }
            } catch {
                guard !Task.isCancelled else { return }
                if step == .saving {
                    step = .failed("Couldn’t save to Keychain. Remove this Mac on the qoo page before trying again.")
                    return
                }
                switch error {
                case DoorFailure.handshake(403): step = .failed("Sign in to Tailscale on this Mac with the qoo owner’s account.")
                case DoorFailure.handshake(409): step = .failed("Another request is pending or the Mac list is full.")
                case DoorFailure.handshake(429): step = .failed("Wait at least a minute before another request.")
                case DoorFailure.closed(1008): step = .failed("Pairing was declined or expired.")
                case DoorFailure.unexpected: step = .failed("Check the Mac name and the qoo site. Use 1–64 printable characters.")
                default: step = .failed("Couldn’t finish pairing. Check the HTTPS site. If you already approved, remove that entry before retrying.")
                }
            }
        }
    }

    func forget() {
        guard case .saved(let id) = step, let site else { return }
        step = .forgetting
        task = Task {
            do {
                try await store.forget(site, id: id)
                if !Task.isCancelled { step = .review }
            } catch {
                if !Task.isCancelled { step = .failed("Couldn’t remove the local pairing. Check Keychain access.") }
            }
        }
    }
}
