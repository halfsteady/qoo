import AppKit

let monitoredEvents: NSEvent.EventTypeMask = [
    .keyDown, .keyUp, .flagsChanged, .leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp,
    .otherMouseDown, .otherMouseUp, .scrollWheel, .leftMouseDragged, .rightMouseDragged, .otherMouseDragged
]

@MainActor func testWindow(_ title: String, _ width: CGFloat, _ height: CGFloat) -> NSWindow {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: width, height: height),
                          styleMask: [.titled, .closable], backing: .buffered, defer: false)
    window.isReleasedWhenClosed = false
    window.title = title
    return window
}

guard Bundle.main.bundleIdentifier == "com.halfsteady.qoo.input-probe" else { exit(2) }
signal(SIGPIPE, SIG_IGN)
let app = NSApplication.shared
guard !NSScreen.screens.isEmpty else { exit(1) }
let args = Array(CommandLine.arguments.dropFirst())
switch args {
case []:
    app.setActivationPolicy(.regular)
    let controller = Controller()
    withExtendedLifetime(controller) { controller.run() }
case ["--fixture", "appkit"], ["--fixture", "swiftui"]:
    app.setActivationPolicy(.accessory)
    let target = Target()
    withExtendedLifetime(target) { target.run(swift: args.last == "swiftui") }
default: exit(2)
}
