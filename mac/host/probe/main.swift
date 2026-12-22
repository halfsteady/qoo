import AppKit

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

let args = Array(CommandLine.arguments.dropFirst())
if bundledProbe && args.first != "fixture" {
    ProbeApp.shared.run()
    exit(0)
}
do {
    switch args {
    case [], ["preflight"]: preflight()
    case ["self-test"]:
        try testFrames(encode: false)
        try testInputReports()
        try testSliceParser()
        try testWire()
    case _ where args.count == 2 && args[0] == "check-examples":
        try checkExamples(path: args[1])
    case ["encode"]: try testFrames(encode: true)
    case ["fixture-stdio"]: try runDemoPipe()
    case ["fixture-video"]: try emitVideo()
    case ["slices"]: try probeSlices()
    case ["capture"]: runCapture(screen: nil)
    case _ where args.count == 2 && args[0] == "capture":
        guard let index = Int(args[1]) else { fail("Expected a display index") }
        runCapture(screen: index)
    case ["windows"]: try runWindows(mode: "windows")
    case _ where args.count == 2 && ["focus", "fixture"].contains(args[0]) &&
                 ["appkit", "swiftui"].contains(args[1]):
        try runWindows(mode: args[0], kind: args[1])
    default: fail("usage: qoo-probe [preflight|self-test|check-examples FILE|encode|slices|fixture-video|fixture-stdio|capture [screen]|windows|focus appkit|focus swiftui]")
    }
} catch { fail(String(describing: error)) }
