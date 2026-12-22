import AppKit

@MainActor func runDesktop(socket: Int32?, interrupt: DispatchSourceSignal? = nil) throws {
    let app = NSApplication.shared
    app.setActivationPolicy(.accessory)
    let server = Server(socket: socket)
    try server.start()
    interrupt?.setEventHandler { @Sendable [weak server] in
        // Keep the deadline off the main queue in case the picker or a
        // blocked viewer prevents orderly shutdown.
        DispatchQueue.global().asyncAfter(deadline: .now() + 1) { _exit(130) }
        DispatchQueue.main.async { [weak server] in server?.interrupted() }
    }
    withExtendedLifetime(server) { app.run() }
}

let arguments = Array(CommandLine.arguments.dropFirst())
switch arguments {
case [], ["--local-stdio"]:
    guard #available(macOS 15.2, *) else { diagnostic("The window picker requires macOS 15.2"); exit(1) }
    do {
        if arguments.isEmpty {
            let interrupt = DispatchSource.makeSignalSource(signal: SIGINT, queue: .global())
            signal(SIGINT, SIG_IGN)
            interrupt.setEventHandler { @Sendable in exit(130) }
            interrupt.resume()
            defer { interrupt.cancel() }
            try Local().withViewer {
                atexit { diagnostic("Sharing ended.") }
                diagnostic("Waiting for one viewer. Ctrl-C stops sharing.")
            } serve: { fd in
                diagnostic("Viewer connected. Ctrl-C stops sharing.")
                try runDesktop(socket: fd, interrupt: interrupt)
            }
        } else {
            guard isatty(STDIN_FILENO) == 0, isatty(STDOUT_FILENO) == 0 else {
                throw LocalError("Use binary pipes for --local-stdio")
            }
            try runDesktop(socket: nil)
        }
    } catch { diagnostic(String(describing: error)); exit(1) }
case ["--list"]:
    Task { @MainActor in
        do { try await listWindows(); exit(0) }
        catch { diagnostic(String(describing: error)); exit(1) }
    }
    RunLoop.main.run()
default:
    diagnostic("usage: qoo-mac-share [--list | --local-stdio]")
    exit(2)
}
