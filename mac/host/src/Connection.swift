import Foundation

// One parser per connection. A malformed stream is terminal, even if more
// messages were coalesced into the same read.
final class Connection {
    private var reader = Framer()
    private var greeted = false
    private(set) var ended = false
    private let output: (Data) throws -> Void

    init(output: @escaping (Data) throws -> Void) throws {
        self.output = output
        try send(.hello("qoo-mac/1"))
    }

    func send(_ message: Host, id: UInt32 = 0) throws {
        guard !ended else { return }
        try output(message.packet(id: id).framed())
        if case .bye = message { ended = true }
    }

    func feed(_ bytes: Data, receive: (UInt32, Viewer) throws -> Void) throws {
        guard !ended else { return }
        do {
            try reader.feed(bytes) { packet in
                guard let message = try Viewer.decode(packet) else { return true }
                switch message {
                case .hello:
                    guard !greeted else { throw WireError.malformed }
                    greeted = true
                case .bye:
                    ended = true
                    return false
                default:
                    guard greeted else { throw WireError.malformed }
                }
                try receive(packet.id, message)
                return !ended
            }
        } catch let error as WireError {
            try send(.bye(error.reason, error == .wrongVersion ? "Wrong version" : "Bad message"))
        }
    }

    func finish() throws {
        guard !ended else { return }
        do { try reader.finish() }
        catch { try send(.bye(2, "Incomplete message")) }
        ended = true
    }
}

// Credit is based on sent pictures. Late acknowledgements after REDRAW or
// resume cannot release newer pictures or stall a new keyframe.
struct PictureCredit {
    private(set) var live = true
    private(set) var needsKey = true
    private(set) var last: UInt32 = 0
    private var retired: UInt32 = 0
    var available: Bool { live && last - retired < 2 }

    mutating func reset(live: Bool) {
        self.live = live
        retired = last
        needsKey = true
    }

    mutating func shown(_ number: UInt32) {
        if number > retired && number <= last { retired = number }
    }

    mutating func issue(key: Bool) throws -> UInt32 {
        guard available, key || !needsKey, last < UInt32.max else { throw WireError.malformed }
        last += 1
        needsKey = false
        return last
    }
}
