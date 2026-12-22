import VideoToolbox

struct VideoError: Error, CustomStringConvertible {
    let description: String
    init(_ message: String) { description = message }
}

func requireOK(_ status: OSStatus, _ operation: String) throws {
    if status != noErr { throw VideoError("\(operation) failed (\(status))") }
}

enum EncoderError: Error { case sliceLimitUnsupported }

final class Encoder {
    private let session: VTCompressionSession

    init(width: Int, height: Int, lowLatency: Bool = true, maxSliceBytes: Int? = nil) throws {
        guard let w = Int32(exactly: width), let h = Int32(exactly: height),
              w > 0, h > 0, w.isMultiple(of: 2), h.isMultiple(of: 2) else {
            throw VideoError("NV12 dimensions must be positive even integers within Int32")
        }
        var result: VTCompressionSession?
        let spec = lowLatency ? [kVTVideoEncoderSpecification_EnableLowLatencyRateControl: true] as CFDictionary : nil
        try requireOK(VTCompressionSessionCreate(
            allocator: nil, width: w, height: h,
            codecType: kCMVideoCodecType_H264, encoderSpecification: spec,
            imageBufferAttributes: nil, compressedDataAllocator: nil, outputCallback: nil,
            refcon: nil, compressionSessionOut: &result), "Create H.264 session")
        guard let result else { throw VideoError("No H.264 session") }
        session = result
        try requireOK(VTSessionSetProperties(session, propertyDictionary: [
            kVTCompressionPropertyKey_RealTime: true,
            kVTCompressionPropertyKey_AllowFrameReordering: false,
            kVTCompressionPropertyKey_AverageBitRate: 15_000_000,
            kVTCompressionPropertyKey_ColorPrimaries: kCVImageBufferColorPrimaries_ITU_R_709_2,
            kVTCompressionPropertyKey_TransferFunction: kCVImageBufferTransferFunction_ITU_R_709_2,
            kVTCompressionPropertyKey_YCbCrMatrix: kCVImageBufferYCbCrMatrix_ITU_R_709_2,
            kVTCompressionPropertyKey_ExpectedFrameRate: 60
        ] as CFDictionary), "Configure H.264")
        if let maxSliceBytes {
            let status = VTSessionSetProperty(session, key: kVTCompressionPropertyKey_MaxH264SliceBytes,
                                              value: maxSliceBytes as CFNumber)
            if status == kVTPropertyNotSupportedErr { throw EncoderError.sliceLimitUnsupported }
            try requireOK(status, "Set maximum slice bytes")
        }
        try requireOK(VTCompressionSessionPrepareToEncodeFrames(session), "Prepare H.264")
    }

    deinit { VTCompressionSessionInvalidate(session) }

    func submit(_ frame: CVPixelBuffer, pts: CMTime, forceKey: Bool = false,
                done: @escaping @Sendable (CMSampleBuffer?) -> Void) throws {
        let options = forceKey ? [kVTEncodeFrameOptionKey_ForceKeyFrame: true] as CFDictionary : nil
        try requireOK(VTCompressionSessionEncodeFrame(
            session, imageBuffer: frame, presentationTimeStamp: pts, duration: .invalid,
            frameProperties: options, infoFlagsOut: nil
        ) { status, flags, output in
            let ok = status == noErr && !flags.contains(.frameDropped) && (output?.totalSampleSize ?? 0) > 0
            done(ok ? output : nil)
        }, "Encode frame")
    }

    func finish() throws {
        try requireOK(VTCompressionSessionCompleteFrames(session, untilPresentationTimeStamp: .invalid),
                      "Flush H.264")
    }
}
