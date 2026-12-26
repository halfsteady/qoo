import VideoToolbox

// One bounded case per process. No app, picker, display, socket or file input.
private func now() -> Double { ProcessInfo.processInfo.systemUptime }

private func cpu() -> Double {
    var r = rusage()
    precondition(getrusage(RUSAGE_SELF, &r) == 0)
    return Double(r.ru_utime.tv_sec + r.ru_stime.tv_sec) + Double(r.ru_utime.tv_usec + r.ru_stime.tv_usec) / 1e6
}

private func footprint() -> Double {
    var info = task_vm_info_data_t()
    let capacity = MemoryLayout.size(ofValue: info) / MemoryLayout<integer_t>.size
    var count = mach_msg_type_number_t(capacity)
    let result = withUnsafeMutablePointer(to: &info) {
        $0.withMemoryRebound(to: integer_t.self, capacity: capacity) {
            task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
        }
    }
    precondition(result == KERN_SUCCESS)
    return Double(info.phys_footprint) / 1048576
}

// Pre-render a cycle of eight immutable surfaces. Move a caret over static
// rows or scroll the entire patterned page. Offset phases across streams.
private func frame(_ pixels: Pixels, phase: Int, scroll: Bool) throws -> CVPixelBuffer {
    var result: CVPixelBuffer?
    let attributes = [kCVPixelBufferIOSurfacePropertiesKey: [:] as CFDictionary] as CFDictionary
    try requireOK(CVPixelBufferCreate(nil, pixels.width, pixels.height, kCVPixelFormatType_32BGRA,
                                      attributes, &result), "Create synthetic frame")
    guard let result else { throw VideoError("Missing surface") }
    try requireOK(CVPixelBufferLockBaseAddress(result, []), "Lock synthetic frame")
    defer { CVPixelBufferUnlockBaseAddress(result, []) }
    let base = CVPixelBufferGetBaseAddress(result)!
    let stride = CVPixelBufferGetBytesPerRow(result)
    for y in 0..<pixels.height {
        let row = (base + y * stride).assumingMemoryBound(to: UInt32.self)
        let v = y + (scroll ? phase * 11 : 0)
        for x in 0..<pixels.width {
            let tile = ((x / 37) &* 1237 ^ (v / 23) &* 137) & 255
            let ink = v % 23 < 13 && x % 9 < 7 && tile > 60
            let caret = !scroll && y >= 90 && y < 110 && (x - phase * 8) / 3 == 80
            row[x] = caret ? 0xff2681ff : ink ? 0xff243045 + UInt32(tile << 8) : 0xfff5f7fa
        }
    }
    return result
}

@MainActor private final class Trial {
    var pumps = [FramePump]()
    var counts: [Int]
    var encoders = Set<String>()
    var created = 0
    var times = [Double]()
    var bytes = 0
    var linkFree = 0.0
    var caret = [CVPixelBuffer]()
    var caretArrival = [Double]()
    var otherArrival = [Double]()
    var start = Double.infinity
    var failure: String?
    let pixels: Pixels

    init(_ count: Int, _ pixels: Pixels) throws {
        self.pixels = pixels
        counts = Array(repeating: 0, count: count)
        let peer = try Connection(helloSent: true) { [weak self] data in try self?.packet(data) }
        for index in 0..<count {
            let id = UInt32(index + 1)
            let route = WindowRoute(app: 1, instance: 1, parent: 0, role: 0, viewOnly: true)
            let session = WindowSession(peer: peer, id: id, route: route, scale: 1)
            let pump = FramePump(session, makeEncoder: { [weak self] size in
                let encoder = try Encoder(width: size.width, height: size.height, sRGB: true)
                self?.created += 1
                self?.encoders.insert(encoder.encoderID ?? "unknown")
                return encoder
            }, failed: { [weak self] in self?.failure = String(describing: $0) })
            session.configure = { [weak pump] _ in pump?.reset() }
            session.pictureDue = { [weak pump] force in
                if force { pump?.resend() } else { pump?.sendIfReady() }
            }
            pumps.append(pump)
            try session.update(WindowInfo(points: CGSize(width: pixels.width, height: pixels.height), title: "Fixture"))
        }
    }

    // Read the fixed fields in a fully framed picture. Normally the viewer
    // acknowledges immediately. In link mode model Output's FIFO ordering
    // with one bottleneck, 10 Mbps and 40 ms propagation each way.
    private func packet(_ data: Data) throws {
        let end = now()
        var fields = Fields(data)
        _ = try fields.u32()
        let kind = try fields.u16()
        guard kind == 0x22 else {
            if kind != 0x20 { failure = "Unexpected packet \(kind) (stream failed or downsized)" }
            return
        }
        _ = try fields.u16()
        let id = try fields.nonzero()
        let number = try fields.nonzero()
        _ = try fields.u32()
        _ = try fields.u32()
        _ = try fields.u16()
        guard try fields.u16() == pixels.width, try fields.u16() == pixels.height else {
            throw VideoError("Unexpected output size")
        }
        _ = try fields.float()
        _ = try fields.float()
        let captured: UInt64 = try fields.read()
        let accepted = Double(captured) / 1e6
        if accepted >= start {
            counts[Int(id) - 1] += 1
            times.append((end - accepted) * 1000)
            bytes += data.count
        }
        let session = pumps[Int(id) - 1].session
        if caret.isEmpty {
            try session.receive(id: id, message: .shown(number, 0))
            return
        }
        linkFree = max(end, linkFree) + Double(data.count) * 8 / 10_000_000
        if accepted >= start {
            let ms = (linkFree + 0.040 - accepted) * 1000
            if id == 1 { caretArrival.append(ms) } else { otherArrival.append(ms) }
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + max(0, linkFree + 0.080 - now())) { [weak self] in
            do { try session.receive(id: id, message: .shown(number, 0)) }
            catch { self?.failure = String(describing: error) }
        }
    }

    func run(_ bank: [CVPixelBuffer], mode: String, duration: Int, baseline: Double) async throws {
        let active = mode == "caret" || mode == "scroll"
        let rate = active ? 30 : 4
        caretArrival.removeAll()
        otherArrival.removeAll()
        times.removeAll(keepingCapacity: true)
        counts = counts.map { _ in 0 }
        bytes = 0
        var peak = footprint()
        var tick = 0, sent = 0
        let before = cpu()
        start = now()
        while tick < rate * duration {
            let wait = start + Double(tick) / Double(rate) - now()
            if wait > 0 { try await Task.sleep(for: .seconds(wait)) }
            tick = max(tick, Int((now() - start) * Double(rate)))
            if tick >= rate * duration { break }
            if tick % rate == 0 { peak = max(peak, footprint()) }
            for (index, pump) in pumps.enumerated() {
                if active {
                    let source = index == 0 && !caret.isEmpty ? caret : bank
                    pump.accept(source[(tick + index) % source.count])
                }
                if tick % max(1, rate / 4) == 0 { pump.checkTimeout() }
            }
            if let failure { throw VideoError(failure) }
            sent += 1
            tick += 1
        }
        let tail = start + Double(duration) - now()
        if tail > 0 { try await Task.sleep(for: .seconds(tail)) }
        let elapsed = now() - start
        let percent = (cpu() - before) * 100 / elapsed
        peak = max(peak, footprint())
        if let failure { throw VideoError(failure) }
        if active && counts.contains(0) { throw VideoError("A stream stopped") }
        if !active && !times.isEmpty { throw VideoError("Unexpected idle picture") }
        let sorted = times.sorted()
        func pct(_ n: Int) -> Double { sorted.isEmpty ? 0 : sorted[(sorted.count - 1) * n / 100] }
        func fmt(_ x: Double) -> String { String(format: "%.2f", x) }
        if !caret.isEmpty {
            func p95(_ values: [Double]) -> String {
                values.isEmpty ? "-" : fmt(values.sorted()[(values.count - 1) * 95 / 100])
            }
            print("link s=\(fmt(elapsed)) caretFPS=\(fmt(Double(counts[0]) / elapsed))",
                  "caretArrivalP95ms=\(p95(caretArrival)) otherArrivalP95ms=\(p95(otherArrival))",
                  "frames=\(counts) Mbps=\(fmt(Double(bytes) * 8e-6 / elapsed))")
            return
        }
        print("\(pixels.width)x\(pixels.height) n=\(pumps.count) \(mode) s=\(fmt(elapsed))",
              "cpu=\(fmt(percent)) baseMiB=\(fmt(baseline)) peakMiB=\(fmt(peak)) endMiB=\(fmt(footprint()))",
              "p50ms=\(fmt(pct(50))) p95ms=\(fmt(pct(95))) ticks=\(sent) frames=\(times.count)",
              "min=\(counts.min()!) max=\(counts.max()!) Mbps=\(fmt(Double(bytes) * 8e-6 / elapsed))",
              "sessions=\(created) encoder=\(encoders.sorted().joined(separator: ","))")
    }
}

@main @MainActor struct EncoderCost {
    nonisolated static let requireHardware = CommandLine.arguments.last == "--hardware"

    static func main() async {
        do { try await measure() }
        catch {
            print("Benchmark failed: \(error)")
            exit(1)
        }
    }

    static func measure() async throws {
        let args = CommandLine.arguments
        guard args.count == (requireHardware ? 6 : 5), let n = Int(args[1]), [1, 4, 8].contains(n),
              let w = Int(args[2]), [1280, 2560].contains(w), ["caret", "scroll", "idle", "link"].contains(args[3]),
              let seconds = Int(args[4]), (1...60).contains(seconds) else {
            throw VideoError("encoder-cost 1|4|8 1280|2560 caret|scroll|idle|link seconds [--hardware]")
        }
        if requireHardware { print("Hardware encoding explicitly required") }
        let pixels = Pixels(width: w, height: w == 1280 ? 800 : 1440)
        let bank = try (0..<8).map { try frame(pixels, phase: $0, scroll: args[3] == "scroll" || args[3] == "link") }
        let baseline = footprint()
        let trial = try Trial(n, pixels)
        if args[3] == "link" {
            trial.caret = try (0..<8).map { try frame(pixels, phase: $0, scroll: false) }
        }
        let mode = args[3] == "scroll" ? "scroll" : "caret"
        try await trial.run(bank, mode: mode, duration: 2, baseline: baseline)
        if args[3] == "idle" {
            try await Task.sleep(for: .milliseconds(250))
            try await trial.run(bank, mode: "still", duration: seconds, baseline: baseline)
            for (index, pump) in trial.pumps.enumerated() {
                try pump.session.receive(id: UInt32(index + 1), message: .live(false))
                precondition(pump.session.pixels == nil)
            }
            try await Task.sleep(for: .milliseconds(250))
            try await trial.run(bank, mode: "paused", duration: seconds, baseline: baseline)
        } else {
            try await trial.run(bank, mode: mode, duration: seconds, baseline: baseline)
        }
    }
}
