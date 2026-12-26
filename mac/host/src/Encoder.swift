import VideoToolbox

struct VideoError: Error, CustomStringConvertible {
    let description: String
    init(_ message: String) { description = message }
}

func requireOK(_ status: OSStatus, _ operation: String) throws {
    if status == kVTVideoEncoderNotAvailableNowErr { throw EncoderError.unavailable }
    if status != noErr { throw VideoError("\(operation) failed (\(status))") }
}

enum EncoderError: Error { case sliceLimitUnsupported, unavailable }

enum EncodeResult {
    case picture(CMSampleBuffer), dropped, unavailable, failed
}

protocol PictureEncoder: AnyObject {
    func encode(_ frame: CVPixelBuffer, pts: CMTime, forceKey: Bool,
                done: @escaping @Sendable (EncodeResult) -> Void) throws
}

final class Encoder: PictureEncoder {
    private let session: VTCompressionSession

    init(width: Int, height: Int, lowLatency: Bool = true, maxSliceBytes: Int? = nil,
         sRGB: Bool = false) throws {
        guard let w = Int32(exactly: width), let h = Int32(exactly: height),
              w > 0, h > 0, w.isMultiple(of: 2), h.isMultiple(of: 2) else {
            throw VideoError("NV12 dimensions must be positive even integers within Int32")
        }
        var result: VTCompressionSession?
        let options = lowLatency ? [kVTVideoEncoderSpecification_EnableLowLatencyRateControl: true] as CFDictionary : nil
        #if QOO_ENCODER_COST
        let spec = EncoderCost.requireHardware
            ? [kVTVideoEncoderSpecification_EnableLowLatencyRateControl: true,
               kVTVideoEncoderSpecification_RequireHardwareAcceleratedVideoEncoder: true] as CFDictionary
            : options
        #else
        let spec = options
        #endif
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
            // Preserve desktop sRGB levels through RGB -> 709 YCbCr.
            // A 709 transfer here would darken midtones before encoding.
            kVTCompressionPropertyKey_TransferFunction: sRGB ? kCVImageBufferTransferFunction_sRGB
                : kCVImageBufferTransferFunction_ITU_R_709_2,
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

    #if QOO_ENCODER_COST
    var encoderID: String? {
        var value: CFTypeRef?
        let status = withUnsafeMutablePointer(to: &value) {
            VTSessionCopyProperty(session, key: kVTCompressionPropertyKey_EncoderID,
                                  allocator: nil, valueOut: $0)
        }
        return status == noErr ? value as? String : nil
    }
    #endif

    deinit { VTCompressionSessionInvalidate(session) }

    func submit(_ frame: CVPixelBuffer, pts: CMTime, forceKey: Bool = false,
                done: @escaping @Sendable (CMSampleBuffer?) -> Void) throws {
        try encode(frame, pts: pts, forceKey: forceKey) { result in
            if case .picture(let sample) = result { done(sample) }
            else { done(nil) }
        }
    }

    func encode(_ frame: CVPixelBuffer, pts: CMTime, forceKey: Bool,
                done: @escaping @Sendable (EncodeResult) -> Void) throws {
        let options = forceKey ? [kVTEncodeFrameOptionKey_ForceKeyFrame: true] as CFDictionary : nil
        try requireOK(VTCompressionSessionEncodeFrame(
            session, imageBuffer: frame, presentationTimeStamp: pts, duration: .invalid,
            frameProperties: options, infoFlagsOut: nil
        ) { status, flags, output in
            if status == kVTVideoEncoderNotAvailableNowErr { done(.unavailable) }
            else if flags.contains(.frameDropped) { done(.dropped) }
            else if status == noErr, let output, output.totalSampleSize > 0 { done(.picture(output)) }
            else { done(.failed) }
        }, "Encode frame")
    }

    func finish() throws {
        try requireOK(VTCompressionSessionCompleteFrames(session, untilPresentationTimeStamp: .invalid),
                      "Flush H.264")
    }
}
