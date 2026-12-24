import CoreMedia
import Foundation

// One compressed picture. Only an IDR with its own parameter sets can
// restart a decoder after a resize, reconnect or failed picture.
struct AccessUnit: Sendable {
    let annexB: Data
    let key: Bool
    let sliceLengths: [Int]

    init(sample: CMSampleBuffer) throws {
        guard sample.numSamples == 1, let format = sample.formatDescription,
              format.mediaSubType == .h264, let block = sample.dataBuffer else {
            throw VideoError("Expected a single H.264 picture")
        }
        var prefix: Int32 = 0
        var count = 0
        try requireOK(CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
            format, parameterSetIndex: 0, parameterSetPointerOut: nil, parameterSetSizeOut: nil,
            parameterSetCountOut: &count, nalUnitHeaderLengthOut: &prefix), "Read AVC format")
        // A CMBlockBuffer need not be contiguous.
        var bytes = [UInt8](repeating: 0, count: CMBlockBufferGetDataLength(block))
        guard !bytes.isEmpty else { throw VideoError("Empty H.264 picture") }
        try requireOK(CMBlockBufferCopyDataBytes(block, atOffset: 0, dataLength: bytes.count,
                                                 destination: &bytes), "Read AVC sample")
        try self.init(avc: bytes, prefix: Int(prefix)) {
            try (0..<count).map { index in
                var ptr: UnsafePointer<UInt8>?
                var size = 0
                try requireOK(CMVideoFormatDescriptionGetH264ParameterSetAtIndex(
                    format, parameterSetIndex: index, parameterSetPointerOut: &ptr,
                    parameterSetSizeOut: &size, parameterSetCountOut: nil,
                    nalUnitHeaderLengthOut: nil), "Read AVC parameter set")
                guard let ptr, size > 0 else { throw VideoError("Missing parameter set") }
                return Data(bytes: ptr, count: size)
            }
        }
    }

    init(avc bytes: [UInt8], prefix: Int, parameterSets: () throws -> [Data]) throws {
        guard [1, 2, 4].contains(prefix) else { throw VideoError("Invalid NAL length size") }
        var i = 0
        var slices = [Int]()
        var idr: Bool?
        var payload = Data()
        payload.reserveCapacity(bytes.count)
        let start: [UInt8] = [0, 0, 0, 1]
        var delimiter = Data()
        while i < bytes.count {
            guard bytes.count - i >= prefix else { throw VideoError("Truncated NAL length") }
            var n = 0
            for _ in 0..<prefix {
                n = (n << 8) | Int(bytes[i])
                i += 1
            }
            guard n > 0, n <= bytes.count - i, bytes[i] & 0x80 == 0 else {
                throw VideoError("Invalid NAL unit")
            }
            let type = bytes[i] & 31
            if type == 1 || type == 5 {
                if let idr, idr != (type == 5) { throw VideoError("Mixed IDR and non-IDR slices") }
                idr = type == 5
                slices.append(n)
            }
            if type == 9 && i == prefix {
                delimiter.append(contentsOf: start)
                delimiter.append(contentsOf: bytes[i..<(i + n)])
            } else {
                payload.append(contentsOf: start)
                payload.append(contentsOf: bytes[i..<(i + n)])
            }
            i += n
        }
        guard let idr else { throw VideoError("No H.264 slices") }
        if idr {
            let sets = try parameterSets()
            let types = sets.compactMap { $0.first.map { $0 & 31 } }
            guard types.contains(7), types.contains(8) else {
                throw VideoError("IDR missing SPS or PPS")
            }
            for set in sets {
                delimiter.append(contentsOf: start)
                delimiter.append(set)
            }
        }
        self.annexB = delimiter.isEmpty ? payload : delimiter + payload
        self.key = idr
        self.sliceLengths = slices
    }
}
