import Foundation

// Shared by viewer sessions in the same host. No wire ids, titles, pixels,
// filters or live streams survive here. An app id can change on reconnect.
@MainActor final class WindowHistory {
    private struct Key: Hashable {
        let number: UInt32
        let pid: Int32
        let launched: Date

        init(_ row: ListedWindow) {
            number = row.number
            pid = row.owner.pid
            launched = row.owner.launched
        }
    }

    private enum Offer { case new, held, offered }

    private struct Record {
        let seen: Bool
        let offer: Offer
        let onScreen: Bool
        let layer: Int
        let size: CGSize
        let verdict: String
        let sharing: ListedWindow.Sharing
        let ax: WindowEvidence.Kind

        func line(_ key: Key, app: SharedApp, gone: Bool = false) -> String {
            let bundle = app.bundle.utf8.prefix(255).map { byte -> UInt8 in
                switch byte {
                case 45, 46, 48...57, 65...90, 95, 97...122: return byte
                default: return 95
                }
            }
            let name = String(decoding: bundle, as: UTF8.self)
            let dimensions = "\(size.width)x\(size.height)"
            return "app=\(name) number=\(key.number) layer=\(layer) size=\(dimensions) " +
                "onScreen=\(gone ? false : onScreen) verdict=\(gone ? "gone" : verdict) " +
                "sharing=\(sharing.rawValue) ax=\(ax.rawValue)"
        }
    }

    private var records = [SharedApp: [Key: Record]]()
    private var inFlight = 0
    private let log: (String) -> Void

    init(log: @escaping (String) -> Void = { _ in }) { self.log = log }

    enum ViewerStage: String {
        case preparing, catalog, ready, expired, cancelled, left, unavailable
    }

    func viewer(_ stage: ViewerStage) {
        log("viewer=\(stage.rawValue)")
    }

    func typing(_ trace: TypingTrace, reason: InputReason?) {
        log(trace.line(reason))
    }

    func input(_ action: DocumentAction, since start: ContinuousClock.Instant, result: InputOutcome,
               why: InputReason? = nil) {
        let kind: String
        switch action {
        case .key: kind = "key"
        case .click: kind = "click"
        case .scroll: kind = "scroll"
        }
        let t = start.duration(to: .now).components
        let ms = t.seconds * 1000 + t.attoseconds / 1_000_000_000_000_000
        let reason = why.map { " why=\($0.rawValue)" } ?? ""
        log("input=\(kind) ms=\(ms) result=\(result.rawValue)\(reason)")
    }

    func forget(_ app: SharedApp) { records.removeValue(forKey: app) }

    // Cancellation does not mean ScreenCaptureKit has actually returned.
    func reserve() -> Bool {
        guard inFlight < 2 else { return false }
        inFlight += 1
        return true
    }

    func returned(after seconds: TimeInterval, cancelled: Bool) {
        inFlight -= 1
        if seconds > 0.5 {
            log("lookup seconds=\(seconds) cancelled=\(cancelled)")
        }
    }

    func timedOut(after seconds: TimeInterval) {
        log("lookup timeout seconds=\(seconds) outstanding=\(inFlight)")
    }

    func seen(_ row: ListedWindow, app: SharedApp) -> Bool {
        records[app]?[Key(row)]?.seen == true
    }

    // An unmatched small window may be an overlay or a real document.
    // Defer its first offer only. Never infer a parent from its bounds.
    func shouldHold(_ row: ListedWindow, app: SharedApp) -> Bool {
        guard row.layer == 0, row.parent == 0, row.info.points.width <= 400,
              row.info.points.height <= 60 else { return false }
        let previous = records[app]?[Key(row)]?.offer
        if previous == .offered { return false }
        return row.ax == .unmatched || (previous == .held && row.ax == .unreadable)
    }

    // Only a successful scan of this subscription can establish that a
    // window disappeared. A failed scan or SHOW 0 says nothing about it.
    func record(_ rows: [ListedWindow], apps: [UInt32: SharedApp],
                held: Set<UInt32>, offered: Set<UInt32>,
                decision: (ListedWindow) -> String) {
        var next = [SharedApp: [Key: Record]]()
        for row in rows {
            guard let app = apps[row.owner.app] else { continue }
            let key = Key(row)
            let old = records[app]?[key]
            let offer: Offer
            if old?.offer == .offered || offered.contains(row.number) { offer = .offered }
            else if held.contains(row.number) { offer = .held }
            else { offer = .new }
            let seen = old?.seen == true || (offer != .held && row.visible && row.excluded == nil &&
                                            row.info.valid && row.number != 0)
            let record = Record(seen: seen, offer: offer, onScreen: row.onScreen ?? row.visible,
                                layer: row.layer, size: row.info.points, verdict: decision(row),
                                sharing: row.sharing, ax: row.ax)
            if old?.verdict != record.verdict || old?.onScreen != record.onScreen || old?.layer != record.layer ||
                old?.sharing != record.sharing || old?.ax != record.ax {
                log(record.line(key, app: app))
            }
            next[app, default: [:]][key] = record
        }
        for app in apps.values {
            if let previous = records[app] {
                for (key, old) in previous where next[app]?[key] == nil {
                    log(old.line(key, app: app, gone: true))
                }
            }
            records[app] = next[app]
        }
    }
}
