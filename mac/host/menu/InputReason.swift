// Closed vocabulary for local diagnostics. Never interpolate API errors,
// process names, paths, document titles or field contents into the log.
enum InputReason: String, Error, CaseIterable {
    case cancelled, timeout, accessibility, capture, session
    case scope, process, bundle, path, launch, signature
    case nofront, front, active, inventory, bounds, offscreen, twin, size
    case axapp, axwindows, axframe, axmatch, axtwin, subrole, minimized, changed
    case children, sheet, main, othermain, focuswindow, otherwindow, focuselement, elementwindow, otherfield
    case axread, hit, control, layout, selection, readonly, write, readback, scroll, key, caret
    case nodocument, multiple

    var outcome: InputOutcome {
        switch self {
        case .cancelled, .timeout, .accessibility, .capture, .session,
             .inventory, .bounds, .changed, .readback: return .dropped
        case .size: return .stale
        case .children, .sheet, .hit, .control, .layout, .selection, .readonly, .write,
             .scroll, .key, .caret, .nodocument, .multiple: return .unsupported
        default: return .denied
        }
    }

    var advice: String {
        switch self {
        case .front, .active:
            return "TextEdit is in front, so click another app on this Mac before checking again."
        case .offscreen, .minimized:
            return "Bring the TextEdit document onto the current Mac desktop and leave another app in front."
        case .twin, .axtwin, .multiple:
            return "Leave just one TextEdit document open and try again."
        case .sheet:
            return "Finish or dismiss any sheets in TextEdit and check again."
        case .main, .othermain, .focuswindow, .otherwindow, .focuselement, .elementwindow, .otherfield, .control:
            return "Click inside the TextEdit document, then switch to another app on this Mac and check again."
        case .scope: return "Check TextEdit in the Apps menu before testing typing."
        case .nodocument: return "Open one disposable TextEdit document and leave it visible."
        case .accessibility: return "Open Qoo → Permissions and check TextEdit control."
        case .capture: return "Open Qoo → Permissions and check screen access."
        case .session: return "Return to the active Mac session and restart app sharing."
        case .process, .bundle, .path, .launch, .signature:
            return "The host could not verify TextEdit, so reselect the system copy in Apps and try again."
        case .layout, .selection, .readonly, .write, .readback, .key, .caret, .scroll, .hit:
            return "Choose an editable TextEdit document and click in its text before switching apps."
        case .size, .changed, .axmatch, .axframe, .bounds:
            return "The document bounds could not be matched, so finish moving or resizing it and try again."
        case .subrole: return "Choose a standard TextEdit document window and close any dialogs."
        case .axapp, .axwindows, .axread, .children:
            return "Accessibility could not read the TextEdit window, so check access and try again."
        case .cancelled, .timeout, .inventory, .nofront:
            return "The host could not finish the check, so wait for the Mac to respond and try again."
        }
    }
}

enum TypingNotice: String {
    #if QOO_FOREGROUND
    case clickMissed = "Click skipped. Check the window on the Mac and click again."
    case clickAgain = "Key skipped. Click this window in qoo, then type again."
    #endif
    case foreground = "TextEdit is in front on the Mac. Click another app there, then type here."
    case offscreen = "Bring the TextEdit document onto the current Mac desktop, leave another app in front, then type here."
}

extension InputReason {
    var notice: TypingNotice? {
        switch self {
        case .front, .active: return .foreground
        case .offscreen: return .offscreen
        default: return nil
        }
    }
}
