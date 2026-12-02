import Foundation
import VideoToolbox
import CoreMedia
import QuartzCore

/// Annex-B 帧 → 硬件异步解码 → 回调交出画面。统计在回调线程累加，读写用锁保护。
final class VideoDecoder {
    var onFrame: ((CVImageBuffer) -> Void)?
    private let statsLock = NSLock()
    private var frames = 0, errors = 0, msTotal = 0.0, msMax = 0.0
    private var sps: Data?, pps: Data?
    private var format: CMVideoFormatDescription?
    private var session: VTDecompressionSession?
    private var sessionInvalid = false

    func takeStats() -> (fps: Int, errors: Int, avgMs: Double, maxMs: Double) {
        statsLock.lock(); defer { frames = 0; errors = 0; msTotal = 0; msMax = 0; statsLock.unlock() }
        return (frames, errors, frames > 0 ? msTotal / Double(frames) : 0, msMax)
    }

    private func record(ok: Bool, ms: Double) {
        statsLock.lock()
        if ok { frames += 1; msTotal += ms; msMax = max(msMax, ms) } else { errors += 1 }
        statsLock.unlock()
    }

    static func splitNALs(_ data: Data) -> [Data] {
        let b = [UInt8](data)
        var starts: [(Int, Int)] = []
        var i = 0
        while i + 2 < b.count {
            if b[i] == 0, b[i + 1] == 0 {
                if b[i + 2] == 1 { starts.append((i, i + 3)); i += 3; continue }
                if i + 3 < b.count, b[i + 2] == 0, b[i + 3] == 1 { starts.append((i, i + 4)); i += 4; continue }
            }
            i += 1
        }
        return starts.enumerated().compactMap { k, s in
            let end = k + 1 < starts.count ? starts[k + 1].0 : b.count
            return end > s.1 ? Data(b[s.1..<end]) : nil
        }
    }

    func decode(accessUnit: Data) {
        var slices: [Data] = []
        for nal in VideoDecoder.splitNALs(accessUnit) {
            switch nal[nal.startIndex] & 0x1F {
            case 7: if nal != sps { sps = nal; format = nil }
            case 8: if nal != pps { pps = nal; format = nil }
            case 1, 5: slices.append(nal)
            default: break
            }
        }
        statsLock.lock(); let invalid = sessionInvalid; sessionInvalid = false; statsLock.unlock()
        if invalid { format = nil }
        if format == nil { rebuildSession() }
        guard let session = session, let format = format, !slices.isEmpty else { return }
        var avcc = Data()
        for s in slices { var l = UInt32(s.count).bigEndian; avcc.append(Data(bytes: &l, count: 4)); avcc.append(s) }
        var block: CMBlockBuffer?
        guard CMBlockBufferCreateWithMemoryBlock(allocator: kCFAllocatorDefault, memoryBlock: nil, blockLength: avcc.count,
                                                 blockAllocator: kCFAllocatorDefault, customBlockSource: nil, offsetToData: 0,
                                                 dataLength: avcc.count, flags: 0, blockBufferOut: &block) == noErr, let bb = block
        else { record(ok: false, ms: 0); return }
        _ = avcc.withUnsafeBytes { CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, blockBuffer: bb, offsetIntoDestination: 0, dataLength: avcc.count) }
        var sample: CMSampleBuffer?
        var size = avcc.count
        guard CMSampleBufferCreateReady(allocator: kCFAllocatorDefault, dataBuffer: bb, formatDescription: format, sampleCount: 1,
                                        sampleTimingEntryCount: 0, sampleTimingArray: nil, sampleSizeEntryCount: 1,
                                        sampleSizeArray: &size, sampleBufferOut: &sample) == noErr, let sb = sample
        else { record(ok: false, ms: 0); return }
        let t0 = CACurrentMediaTime()
        let st = VTDecompressionSessionDecodeFrame(session, sampleBuffer: sb, flags: [._EnableAsynchronousDecompression],
                                                   infoFlagsOut: nil) { [weak self] status, _, image, _, _ in
            guard let self = self else { return }
            if status == noErr, let image = image {
                self.record(ok: true, ms: (CACurrentMediaTime() - t0) * 1000)
                self.onFrame?(image)
            } else {
                if status == kVTInvalidSessionErr { self.statsLock.lock(); self.sessionInvalid = true; self.statsLock.unlock() }
                self.record(ok: false, ms: 0)
            }
        }
        if st != noErr {
            record(ok: false, ms: 0)
            if st == kVTInvalidSessionErr { self.format = nil }  // 下一个访问单元重建会话
        }
    }

    private func rebuildSession() {
        guard let sps = sps, let pps = pps else { return }
        if let s = session { VTDecompressionSessionWaitForAsynchronousFrames(s); VTDecompressionSessionInvalidate(s); session = nil }
        var fmt: CMFormatDescription?
        let st = sps.withUnsafeBytes { s in pps.withUnsafeBytes { p -> OSStatus in
            let ptrs = [s.bindMemory(to: UInt8.self).baseAddress!, p.bindMemory(to: UInt8.self).baseAddress!]
            return CMVideoFormatDescriptionCreateFromH264ParameterSets(allocator: kCFAllocatorDefault, parameterSetCount: 2,
                                                                       parameterSetPointers: ptrs, parameterSetSizes: [sps.count, pps.count],
                                                                       nalUnitHeaderLength: 4, formatDescriptionOut: &fmt)
        } }
        guard st == noErr, let f = fmt else { record(ok: false, ms: 0); return }
        format = f
        let attrs: [CFString: Any] = [kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange,
                                      kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any]]
        var s: VTDecompressionSession?
        let cst = VTDecompressionSessionCreate(allocator: kCFAllocatorDefault, formatDescription: f, decoderSpecification: nil,
                                               imageBufferAttributes: attrs as CFDictionary, outputCallback: nil, decompressionSessionOut: &s)
        if cst != noErr || s == nil { record(ok: false, ms: 0); format = nil; session = nil; return }
        session = s
        if let s = s { VTSessionSetProperty(s, key: kVTDecompressionPropertyKey_RealTime, value: kCFBooleanTrue) }
    }
}
