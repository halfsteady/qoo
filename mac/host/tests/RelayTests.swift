import Foundation

// Test-only path injection. Production endpoints always use the account home.
@main struct RelayTests {
    static func main() {
        let shellTest = Array(CommandLine.arguments.dropFirst()) == ["--stdio"]
        let folder = shellTest ? ".qoo-share" : CommandLine.arguments[2]
        do {
            if shellTest || CommandLine.arguments[1] == "relay" {
                try runRelay(folder: folder)
                return
            }
            if CommandLine.arguments[1] == "retry" {
                var contended = false, ready = false
                try Local(folder: folder).withViewer(cancelled: {
                    if !contended {
                        contended = true
                        FileHandle.standardOutput.write(Data("contended\n".utf8))
                    }
                    return ready
                }, waiting: { ready = true }, serve: { _ in throw LocalError("Unexpected viewer") })
                guard contended && ready else { throw LocalError("Expected lock retry then listener") }
                return
            }
            try Local(folder: folder).withViewer {
                FileHandle.standardOutput.write(Data("waiting\n".utf8))
            } serve: { fd in
                FileHandle.standardOutput.write(Data("connected\n".utf8))
                let file = FileHandle(fileDescriptor: fd, closeOnDealloc: false)
                let child = Process()
                child.executableURL = URL(fileURLWithPath: "build/qoo-probe")
                child.arguments = ["fixture-stdio"]
                child.standardInput = file
                child.standardOutput = file
                try child.run()
                child.waitUntilExit()
                guard child.terminationStatus == 0 else { throw LocalError("Fixture failed") }
            }
        } catch {
            FileHandle.standardError.write(Data("\(error)\n".utf8))
            exit(shellTest || CommandLine.arguments[1] == "relay" ? relayFailureStatus(error) : 1)
        }
    }
}
