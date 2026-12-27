import Foundation

enum WireError: Error, Equatable {
    case wrongVersion, malformed
    var reason: UInt8 { self == .wrongVersion ? 1 : 2 }
}

// Only a decoder failure can be attributed to the remote peer.
enum HostError: Error {
    case invalidMessage, invalidGeometry, credit, callback(WireError)
}

struct Body {
    private(set) var data = Data()

    mutating func put<T: FixedWidthInteger>(_ value: T) {
        withUnsafeBytes(of: value.bigEndian) { data.append(contentsOf: $0) }
    }
    mutating func byte(_ value: UInt8) { data.append(value) }
    mutating func flag(_ value: Bool) { byte(value ? 1 : 0) }
    mutating func float(_ value: Float) throws {
        guard value.isFinite else { throw HostError.invalidMessage }
        put(value.bitPattern)
    }
    mutating func string(_ value: String) throws {
        guard let n = UInt16(exactly: value.utf8.count) else { throw HostError.invalidMessage }
        put(n)
        data.append(contentsOf: value.utf8)
    }
    mutating func append(_ bytes: Data) { data.append(bytes) }
}

struct Fields {
    private var bytes: Data
    init(_ bytes: Data) { self.bytes = bytes }

    mutating func read<T: FixedWidthInteger>() throws -> T {
        let n = MemoryLayout<T>.size
        guard bytes.count >= n else { throw WireError.malformed }
        let raw = bytes.withUnsafeBytes { $0.loadUnaligned(as: T.self) }
        bytes.removeFirst(n)
        return T(bigEndian: raw)
    }
    mutating func u8() throws -> UInt8 { try read() }
    mutating func u16() throws -> UInt16 { try read() }
    mutating func u32() throws -> UInt32 { try read() }
    mutating func flag() throws -> Bool { try u8() != 0 }
    mutating func nonzero() throws -> UInt32 {
        let value = try u32()
        guard value != 0 else { throw WireError.malformed }
        return value
    }
    mutating func float(_ range: ClosedRange<Float>? = nil) throws -> Float {
        let value = Float(bitPattern: try u32())
        guard value.isFinite, range?.contains(value) != false else { throw WireError.malformed }
        return value
    }
    mutating func string() throws -> String {
        let n = Int(try u16())
        guard n <= bytes.count, let value = String(data: bytes.prefix(n), encoding: .utf8)
        else { throw WireError.malformed }
        bytes.removeFirst(n)
        return value
    }
}

struct Packet: Equatable {
    let kind: UInt16
    let id: UInt32
    let body: Data

    func framed(includeHeaderInLimit: Bool = false) throws -> Data {
        guard body.count <= Framer.bodyLimit else { throw HostError.invalidMessage }
        var result = Data()
        var rest = body
        repeat {
            let n = min(rest.count, includeHeaderInLimit ? 65_536 - 12 : 65_536)
            var header = Body()
            header.put(UInt32(n))
            header.put(kind)
            header.put(UInt16(n < rest.count ? 1 : 0))
            header.put(id)
            result.append(header.data)
            result.append(rest.prefix(n))
            rest.removeFirst(n)
        } while !rest.isEmpty
        return result
    }
}

// Feed only bounded reads. A callback receives each complete message before
// the next header is read, including when one read completes several bodies.
struct Framer {
    static let bodyLimit = 32 * 1024 * 1024
    private struct Key: Hashable { let kind: UInt16; let id: UInt32 }
    private var buffer = Data()
    private var parts = [Key: Data]()
    private var pending = 0

    // Return false from receive to stop at BYE, even within one read.
    mutating func feed(_ input: Data, receive: (Packet) throws -> Bool) throws {
        // removeFirst advances a Data slice. Rebase only after consuming
        // packets, so a partial body can still grow without repeated copies.
        defer {
            if buffer.startIndex != 0 { buffer = Data(buffer) }
        }
        buffer.append(input)
        while buffer.count >= 12 {
            var header = Fields(buffer.prefix(12))
            let size = Int(try header.u32())
            let kind = try header.u16()
            let flags = try header.u16()
            let id = try header.u32()
            guard size <= 1024 * 1024 else { throw WireError.malformed }
            guard buffer.count >= 12 + size else { return }
            buffer.removeFirst(12)
            let key = Key(kind: kind, id: id)
            let more = flags & 1 != 0
            let previous = parts[key]?.count ?? 0
            guard previous + size <= Self.bodyLimit, pending + size <= 2 * Self.bodyLimit,
                  !more || size > 0 else { throw WireError.malformed }
            // Consume the entire part before delivery. If a local callback
            // throws, the unread bytes must still begin at a header.
            let part = buffer.prefix(size)
            buffer.removeFirst(size)
            if more || previous > 0 {
                // Bound metadata as well as payload for many tiny fragments.
                guard previous > 0 || parts.count < 4096 else { throw WireError.malformed }
                parts[key, default: Data()].append(part)
                pending += size
                if !more, let body = parts.removeValue(forKey: key) {
                    pending -= body.count
                    guard try receive(Packet(kind: kind, id: id, body: body)) else { return }
                }
            } else {
                guard try receive(Packet(kind: kind, id: id, body: part)) else { return }
            }
        }
    }

    func finish() throws {
        guard buffer.isEmpty, parts.isEmpty else { throw WireError.malformed }
    }
}
