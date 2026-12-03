import Foundation
import VideoToolbox
import CoreMedia
import QuartzCore

/// Annex-B 帧 → 硬件异步解码 → 回调交出画面。统计在回调线程累加，读写用锁保护。
final class VideoDecoder {
    var onFrame: ((CVImageBuffer) -> Void)?
    /// 解码器需要一个完整帧（IDR）才能恢复；最多每 500ms 调用一次
    var onNeedKeyframe: (() -> Void)?
    private var waitingForIDR = true  // 受 statsLock 保护：丢弃非 IDR 直到一个含 IDR 的访问单元解码成功
    private var lastRequest = 0.0
    private var dropped = 0, lastError: OSStatus = 0  // lastError 为本统计周期内最后一次错误
    private let statsLock = NSLock()
    private var frames = 0, errors = 0, msTotal = 0.0, msMax = 0.0
    private var sps: Data?, pps: Data?
    private var format: CMVideoFormatDescription?
    private var session: VTDecompressionSession?
    private var sessionInvalid = false

    func takeStats() -> (fps: Int, errors: Int, avgMs: Double, maxMs: Double, dropped: Int, lastError: Int) {
        statsLock.lock(); defer { frames = 0; errors = 0; msTotal = 0; msMax = 0; dropped = 0; lastError = 0; statsLock.unlock() }
        return (frames, errors, frames > 0 ? msTotal / Double(frames) : 0, msMax, dropped, Int(lastError))
    }

    /// 进入「等 IDR」状态（可带错误码），并按 500ms 限频请求关键帧
    private func enterWaiting(error: OSStatus = 0, request: Bool = true) {
        statsLock.lock()
        waitingForIDR = true
        if error != 0 { lastError = error }
        statsLock.unlock()
        if request { requestKeyframeIfDue() }
    }

    private func requestKeyframeIfDue() {
        let now = CACurrentMediaTime()
        statsLock.lock()
        let due = now - lastRequest >= 0.5
        if due { lastRequest = now }
        statsLock.unlock()
        if due { onNeedKeyframe?() }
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
        var hasIDR = false
        for nal in VideoDecoder.splitNALs(accessUnit) {
            switch nal[nal.startIndex] & 0x1F {
            case 7: if nal != sps { sps = nal; format = nil }
            case 8: if nal != pps { pps = nal; format = nil }
            case 1: slices.append(nal)
            case 5: slices.append(nal); hasIDR = true
            default: break
            }
        }
        statsLock.lock(); let invalid = sessionInvalid; sessionInvalid = false; statsLock.unlock()
        if invalid { format = nil }
        if format == nil { rebuildSession(); enterWaiting(request: !hasIDR) }
        guard let session = session, let format = format, !slices.isEmpty else { return }
        statsLock.lock(); let waiting = waitingForIDR; statsLock.unlock()
        if waiting && !hasIDR {
            statsLock.lock(); dropped += 1; statsLock.unlock()
            requestKeyframeIfDue()
            return
        }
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
        // IDR 按序提交：其后的 P 帧可直接送入。先清标志再提交，免得回调里的失败（重新进入等待）被后清的覆盖
        if hasIDR { statsLock.lock(); waitingForIDR = false; statsLock.unlock() }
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
                self.enterWaiting(error: status)
            }
        }
        if st != noErr {
            record(ok: false, ms: 0)
            if st == kVTInvalidSessionErr { self.format = nil }  // 下一个访问单元重建会话
            enterWaiting(error: st)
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
