import Foundation

// Value-only projection shared by the window, status menu and previews.
struct HostState: Equatable {
    enum Section: CaseIterable { case state, share, apps, typing, access }
    enum SiteRow: CaseIterable { case address, actions }
    enum Row: String, CaseIterable {
        case state = "Not sharing", open = "Open Qoo…", one = "Share One Window…"
        case apps = "Share My Apps", stop = "Stop Sharing", more = "More", quit = "Quit Qoo Mac Host"
    }
    enum More: String, CaseIterable {
        case check = "Check Typing…", report = "No typing check yet"
        case awake = "Keep Display Awake While Connected"
        case one = "Share One Window via SSH…", apps = "Share My Apps via SSH…"
        case launch = "Share Apps via SSH on Launch"
        case account = "Local account", viewer = "No viewer connected", selection = "No window selected"
    }

    var phase = Sharing.Phase.idle
    var pairing = false
    var origin: String?
    var suffix: String?
    var checkingSite = false
    var updatePage: URL?
    var warnAboutAccess = false
    var ssh = false
    var automatic = false
    var sharingApps = false
    var count = 0
    var hasTextEdit = false
    var connected = false
    var allowed = false
    var expired = false
    enum Retry { case one, apps }
    var retry: Retry?
    var fault: String?
    var access: AccessReport?
    var sections: [Section] { Section.allCases }
    var siteRows: [SiteRow] { pairing && origin != nil ? SiteRow.allCases : [] }
    var canEditSite: Bool { idle && !checkingSite }
    var menu: [Row] { Row.allCases }
    var more: [More] { More.allCases }
    var idle: Bool { phase == .idle }
    var canStop: Bool { !idle && phase != .stopping }
    var canStart: Bool { canEditSite && (!pairing || origin != nil) }
    var canStartApps: Bool { canStart && count > 0 && (!pairing || access?.screen == true) }
    var canType: Bool {
        sharingApps && phase == .connected && connected && !expired && hasTextEdit &&
            access?.screen == true && access?.control == true
    }

    var title: String {
        guard !idle else { return "Not sharing" }
        let via = ssh ? (automatic ? " · SSH on launch" : " · SSH") : ""
        if phase == .stopping { return "Stopping…" + via }
        if phase == .starting { return "Starting…" + via }
        if sharingApps {
            return (count == 1 ? "Sharing 1 app" : "Sharing \(count) apps") + via
        }
        return (phase == .sharing ? "Sharing one window" : "One window") + via
    }

    var detail: String {
        if let fault { return fault }
        if expired { return "Checking the shared apps again…" }
        switch phase {
        case .idle:
            if !pairing { return "SSH sharing is available for this Mac account." }
            if checkingSite { return "Checking saved sites…" }
            guard origin != nil, let suffix else { return "Connect to qoo below, or use SSH from More." }
            return "Paired · Mac ID \(suffix)"
        case .waiting: return "Waiting · Open Apps → Mac windows in qoo."
        case .choosing: return "Choose a window in the Mac picker."
        case .connected where !connected: return "Waiting for qoo to connect…"
        case .connected, .sharing:
            return ssh ? "Viewer connected via SSH" : "Connected to \(origin ?? "qoo")"
        default: return phase.rawValue
        }
    }

    var oneReason: String {
        if !idle { return sharingApps ? "Stop app sharing first." : "One window is for looking only." }
        if checkingSite { return "Checking saved sites…" }
        if !canStart { return "Connect to qoo first." }
        return "Choose it on this Mac. For looking only."
    }

    var appsReason: String {
        if !idle { return sharingApps ? "Sharing all windows of enabled apps." : "Stop sharing this window first." }
        if checkingSite { return "Checking saved sites…" }
        if !canStart { return "Connect to qoo first." }
        if count == 0 { return "Add or switch on an app below." }
        guard let access else { return "Checking access on this Mac…" }
        if !access.screen {
            return pairing ? "Set up Screen Recording below to show app windows."
                : "Without screen access, viewers can only list and open apps."
        }
        return "All windows of the apps switched on below."
    }

    var typingReason: String {
        if !idle && !sharingApps { return "One window is for looking only. Share My Apps to type in TextEdit." }
        if !hasTextEdit { return "Only TextEdit supports typing. Add it or switch it on above." }
        if expired { return "Waiting for the app list to refresh." }
        guard let access else { return "Checking access on this Mac…" }
        if !access.screen && !access.control { return "Set up screen and control access below for TextEdit." }
        if !access.screen { return "Set up Screen Recording below for TextEdit." }
        if !access.control { return "Set up control access below for TextEdit." }
        if !canType { return "Share My Apps and connect a viewer to type in TextEdit." }
        return "Background TextEdit documents only. Resets on disconnect."
    }
}
