import Foundation

// One parser per connection. A malformed stream is terminal, even if more
// messages were coalesced into the same read.
final class Connection {
    private var reader = Framer()
    private var greeted = false
    private(set) var ended = false
    // A paired host can stop forwarding between complete WebSocket messages.
    var includeHeaderInLimit = false
    private let output: (Data) throws -> Void

    init(helloSent: Bool = false, output: @escaping (Data) throws -> Void) throws {
        self.output = output
        if !helloSent { try send(.hello("qoo-mac/1")) }
    }

    // A window outside the wire's range stays local. Do not send pictures
    // for it until a representable WINDOW has been published.
    @discardableResult
    func send(_ message: Host, id: UInt32 = 0) throws -> Bool {
        guard !ended else { return false }
        let packet: Packet
        do { packet = try message.packet(id: id) }
        catch HostError.invalidGeometry { return false }
        try output(packet.framed(includeHeaderInLimit: includeHeaderInLimit))
        if case .bye = message { ended = true }
        return true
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
                do { try receive(packet.id, message) }
                catch let error as WireError { throw HostError.callback(error) }
                return !ended
            }
        } catch let error as WireError {
            try send(.bye(error.reason, error == .wrongVersion ? "Wrong version" : "Bad message"))
        }
    }

    // Even a failed final write must retire asynchronous video callbacks.
    func disconnect() { ended = true }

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

    // A local pause does not acknowledge pictures already on the wire.
    mutating func requireKey() { needsKey = true }

    mutating func reset(live: Bool) {
        self.live = live
        retired = last
        needsKey = true
    }

    mutating func shown(_ number: UInt32) {
        if number > retired && number <= last { retired = number }
    }

    mutating func issue(key: Bool) throws -> UInt32 {
        guard available, key || !needsKey, last < UInt32.max else { throw HostError.credit }
        last += 1
        needsKey = false
        return last
    }
}
