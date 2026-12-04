import Foundation
import VideoToolbox
import CoreMedia
import QuartzCore

/// 带长度前缀的 NAL → 硬件异步解码 → 回调交出画面。
/// 每个世代由一条「画面配置」开始：收到就重建解码会话，并等这个世代的完整帧。
final class VideoDecoder {
    struct Output {
        let epoch: UInt16, seq: UInt32
        let tRecv: UInt64, tDecoded: UInt64
        let image: CVImageBuffer
        let luma: UInt8?  // 画面中心 16×16 的亮度均值；没开亮度探测时为 nil
    }
    struct Stats {
        var fps = 0, errors = 0, dropped = 0, lastError = 0, inflightMax = 0
        var avgMs = 0.0, maxMs = 0.0
        var vtMatrix = ""  // 解码器自己给画面标的色彩矩阵（没标是空串）；只为核对颜色，进每秒统计
    }

    /// 每解出一帧调用一次（VideoToolbox 的线程）
    var onFrame: ((Output) -> Void)?
    /// 需要一个完整帧才能继续：reason 1 解码出错、2 会话建不起来、3 长时间无帧；code 是系统错误码；同一原因最多每 500 ms 一次
    var onNeedKeyframe: ((_ reason: UInt8, _ code: Int32, _ epoch: UInt16) -> Void)?
    /// 回传一块（规格 4.3）：armReadback 之后解出的第一帧，把那块像素拷出来交给它，只回一次（VideoToolbox 的线程）
    var onReadback: ((ReadbackMsg) -> Void)?
    /// 亮度探测开关（规格 4.1 甲）。控制读线程写、画面读线程读，所以过锁。
    var probeLuma: Bool {
        get { lock.lock(); defer { lock.unlock() }; return probeLumaOn }
        set { lock.lock(); probeLumaOn = newValue; lock.unlock() }
    }

    private let decodeLock = NSLock()  // configure / decode / invalidate / reset 互斥（它们可能来自先后两条画面连接的读线程）
    private var epoch: UInt16?         // 写：同时拿着 decodeLock 和 lock；读：拿着其中任意一把
    private var format: CMVideoFormatDescription?
    private var session: VTDecompressionSession?

    private let lock = NSLock()        // 保护下面这些；解码回调在别的线程
    private var waitingForIDR = true
    private var probeLumaOn = false
    private var readbackRect: [UInt16]?  // 等着回传的矩形；回传一次后清掉
    private var outputFullRange = false  // 这一世代解码输出是不是全范围（由画面配置定）
    private var colorMatrix: UInt8 = 0   // 画面配置里的色彩矩阵：1 是 BT.709，0 是未指定
    private var vtMatrix = ""
    private var frames = 0, errors = 0, dropped = 0, lastError: OSStatus = 0
    private var msTotal = 0.0, msMax = 0.0
    private var inflight = 0, inflightMax = 0
    private var lastRequest = 0.0
    private var lastGood = CACurrentMediaTime()

    func takeStats() -> Stats {
        lock.lock(); defer { lock.unlock() }
        let s = Stats(fps: frames, errors: errors, dropped: dropped, lastError: Int(lastError), inflightMax: inflightMax,
                      avgMs: frames > 0 ? msTotal / Double(frames) : 0, maxMs: msMax, vtMatrix: vtMatrix)
        frames = 0; errors = 0; dropped = 0; lastError = 0; msTotal = 0; msMax = 0; inflightMax = inflight
        return s
    }

    /// 新的控制会话：忘掉旧世代号（电脑端每个会话的世代从 1 重新数）。
    func reset() {
        decodeLock.lock(); defer { decodeLock.unlock() }
        teardown()
        lock.lock(); epoch = nil; lock.unlock()
    }

    /// App 即将失去前台：主动丢掉解码会话（系统在后台会回收它，回来再用会报 -12903）。
    /// 回到前台后电脑会开新世代、先发画面配置，那时重建。
    func invalidate() {
        decodeLock.lock(); defer { decodeLock.unlock() }
        teardown()
    }

    /// 下一帧解出来时回传这块矩形（[x, y, w, h]，画面像素）。任意线程。
    func armReadback(_ rect: [UInt16]) {
        lock.lock(); readbackRect = rect; lock.unlock()
    }

    private func teardown() {
        if let s = session {
            VTDecompressionSessionWaitForAsynchronousFrames(s)
            VTDecompressionSessionInvalidate(s)
        }
        session = nil; format = nil
        lock.lock(); waitingForIDR = true; inflight = 0; readbackRect = nil; lock.unlock()
    }

    /// 画面配置：世代号比当前新（或还没有世代）就重建解码会话，进入「等完整帧」；旧世代的配置忽略。
    func configure(_ c: ConfigMsg) {
        decodeLock.lock(); defer { decodeLock.unlock() }
        if let e = epoch, !Wire.isNewer(c.epoch, than: e) { return }
        teardown()
        // 新世代：要完整帧的限频从头算。电脑端按世代去重，上个世代刚要过不该把这个世代的请求压掉
        // 解码输出的范围跟着码流走，解码器里不做范围换算：码流是有限范围（或没说）就要有限范围的输出
        let full = c.fullRange == 1
        lock.lock()
        epoch = c.epoch; lastGood = CACurrentMediaTime(); lastRequest = 0
        outputFullRange = full; colorMatrix = c.matrix; vtMatrix = ""
        lock.unlock()
        var fmt: CMFormatDescription?
        let sps = c.sps, pps = c.pps
        // 空的参数集建不了会话（空 Data 也没有可取的地址）：按「会话建不起来」处理
        guard !sps.isEmpty, !pps.isEmpty else { fail(status: -1, epoch: c.epoch, reason: 2); return }
        var st = sps.withUnsafeBytes { (s: UnsafeRawBufferPointer) -> OSStatus in
            pps.withUnsafeBytes { (p: UnsafeRawBufferPointer) -> OSStatus in
                let ptrs = [s.bindMemory(to: UInt8.self).baseAddress!, p.bindMemory(to: UInt8.self).baseAddress!]
                return CMVideoFormatDescriptionCreateFromH264ParameterSets(allocator: kCFAllocatorDefault, parameterSetCount: 2,
                                                                           parameterSetPointers: ptrs, parameterSetSizes: [sps.count, pps.count],
                                                                           nalUnitHeaderLength: 4, formatDescriptionOut: &fmt)
            }
        }
        if st == noErr, let f = fmt {
            let pixelFormat = full ? kCVPixelFormatType_420YpCbCr8BiPlanarFullRange : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
            // Metal 兼容：自己画的那条显示路径要把这块画面零拷贝成纹理，不声明的话建纹理可能失败
            let attrs: [CFString: Any] = [kCVPixelBufferPixelFormatTypeKey: pixelFormat,
                                          kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any],
                                          kCVPixelBufferMetalCompatibilityKey: true]
            var s: VTDecompressionSession?
            st = VTDecompressionSessionCreate(allocator: kCFAllocatorDefault, formatDescription: f, decoderSpecification: nil,
                                              imageBufferAttributes: attrs as CFDictionary, outputCallback: nil, decompressionSessionOut: &s)
            if st == noErr, let s = s {
                VTSessionSetProperty(s, key: kVTDecompressionPropertyKey_RealTime, value: kCFBooleanTrue)
                format = f; session = s
                return
            }
        }
        fail(status: st == noErr ? -1 : st, epoch: c.epoch, reason: 2)
    }

    /// 一帧。世代不是当前世代、还没有解码会话、或者在等完整帧而这帧不是：丢弃并计数。
    /// 没有任何非空 NAL 的帧（协议上合法）也只丢弃并计数：不交给解码器、不算错误、不要完整帧、不回报。
    func decode(_ f: FrameMsg, tRecv: UInt64) {
        decodeLock.lock(); defer { decodeLock.unlock() }
        let nals = Wire.dropEmptyNALs(f.nals)  // 长度为 0 的 NAL 不交给解码器
        guard f.epoch == self.epoch, let session = session, let format = format, !nals.isEmpty else {
            lock.lock(); dropped += 1; lock.unlock()
            return
        }
        lock.lock()
        let waiting = waitingForIDR
        if waiting && !f.isIDR { dropped += 1 }
        lock.unlock()
        if waiting && !f.isIDR { return }

        var block: CMBlockBuffer?
        let count = nals.count
        guard CMBlockBufferCreateWithMemoryBlock(allocator: kCFAllocatorDefault, memoryBlock: nil, blockLength: count,
                                                 blockAllocator: kCFAllocatorDefault, customBlockSource: nil, offsetToData: 0,
                                                 dataLength: count, flags: 0, blockBufferOut: &block) == noErr, let bb = block
        else { fail(status: -2, epoch: f.epoch, reason: 1); return }
        _ = nals.withUnsafeBytes { CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, blockBuffer: bb, offsetIntoDestination: 0, dataLength: count) }
        var sample: CMSampleBuffer?
        var size = count
        guard CMSampleBufferCreateReady(allocator: kCFAllocatorDefault, dataBuffer: bb, formatDescription: format, sampleCount: 1,
                                        sampleTimingEntryCount: 0, sampleTimingArray: nil, sampleSizeEntryCount: 1,
                                        sampleSizeArray: &size, sampleBufferOut: &sample) == noErr, let sb = sample
        else { fail(status: -3, epoch: f.epoch, reason: 1); return }

        // 完整帧按序提交，其后的帧可以直接送入：先清「等完整帧」再提交，免得回调里的失败被后清的覆盖
        lock.lock()
        if f.isIDR { waitingForIDR = false }
        inflight += 1; inflightMax = max(inflightMax, inflight)
        lock.unlock()
        let t0 = CACurrentMediaTime()
        let ep = f.epoch, seq = f.seq, probe = probeLuma
        var failed = false  // 同一帧的失败只算一次：提交返回错误时，回调可能也带着错误再来一次
        let st = VTDecompressionSessionDecodeFrame(session, sampleBuffer: sb, flags: [._EnableAsynchronousDecompression],
                                                   infoFlagsOut: nil) { [weak self] status, _, image, _, _ in
            guard let self = self else { return }
            let now = CACurrentMediaTime()
            self.lock.lock()
            self.inflight = max(0, self.inflight - 1)
            let already = failed
            if status != noErr || image == nil { failed = true }
            self.lock.unlock()
            if status == noErr, let image = image {
                self.lock.lock()
                self.frames += 1
                let ms = (now - t0) * 1000
                self.msTotal += ms; self.msMax = max(self.msMax, ms); self.lastGood = now
                let first = self.frames == 1, matrix = self.colorMatrix, full = self.outputFullRange
                let rect = self.readbackRect
                self.readbackRect = nil
                self.lock.unlock()
                if first {  // 每秒看一次解码器自己标的矩阵（在我们改标记之前）
                    let m = (CVBufferGetAttachment(image, kCVImageBufferYCbCrMatrixKey, nil)?.takeUnretainedValue() as? String) ?? ""
                    self.lock.lock(); self.vtMatrix = m; self.lock.unlock()
                }
                if matrix == 1 { VideoDecoder.tagBT709(image) }
                if let rect = rect, let m = VideoDecoder.readback(image, rect: rect, epoch: ep, seq: seq, full: full) {
                    self.onReadback?(m)
                }
                self.onFrame?(Output(epoch: ep, seq: seq, tRecv: tRecv, tDecoded: nowUs(), image: image,
                                     luma: probe ? VideoDecoder.centerLuma(image) : nil))
            } else if !already {
                self.fail(status: status == noErr ? -4 : status, epoch: ep, reason: 1)
            }
        }
        if st != noErr {
            lock.lock()
            let already = failed
            failed = true
            lock.unlock()
            if !already { fail(status: st, epoch: ep, reason: 1) }
        }
    }

    /// 记一次错误，进入「等完整帧」，按 500 ms 限频向电脑要完整帧。
    private func fail(status: OSStatus, epoch: UInt16, reason: UInt8) {
        let now = CACurrentMediaTime()
        lock.lock()
        errors += 1; lastError = status; waitingForIDR = true
        let due = now - lastRequest >= 0.5
        if due { lastRequest = now }
        lock.unlock()
        if due { onNeedKeyframe?(reason, status, epoch) }
    }

    /// 每秒调用一次。active 为真（没暂停、画面连接在）时，连续 2 秒没有任何帧解码成功就要一次完整帧。
    /// 在主线程调用，所以不拿 decodeLock（重建解码会话时它会被占住一阵），世代号从 lock 下读。
    func checkStall(active: Bool) {
        let now = CACurrentMediaTime()
        lock.lock()
        let e = epoch
        if !active { lastGood = now }  // 暂停或没有画面连接的时间不算
        let due = active && e != nil && now - lastGood >= 2 && now - lastRequest >= 2
        if due { lastRequest = now }
        lock.unlock()
        if due, let e = e { onNeedKeyframe?(3, 0, e) }
    }

    /// 画面配置说码流是 BT.709：把这一条写到画面上，显示图层按它转成 RGB（不依赖解码器自己猜）。
    static func tagBT709(_ image: CVImageBuffer) {
        CVBufferSetAttachment(image, kCVImageBufferYCbCrMatrixKey, kCVImageBufferYCbCrMatrix_ITU_R_709_2, .shouldPropagate)
        CVBufferSetAttachment(image, kCVImageBufferColorPrimariesKey, kCVImageBufferColorPrimaries_ITU_R_709_2, .shouldPropagate)
        CVBufferSetAttachment(image, kCVImageBufferTransferFunctionKey, kCVImageBufferTransferFunction_ITU_R_709_2, .shouldPropagate)
    }

    /// 把解码结果里的一块矩形原样拷出来（NV12）。画面不是双平面、矩形不合法时返回 nil。
    static func readback(_ image: CVImageBuffer, rect: [UInt16], epoch: UInt16, seq: UInt32, full: Bool) -> ReadbackMsg? {
        CVPixelBufferLockBaseAddress(image, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
        guard CVPixelBufferGetPlaneCount(image) == 2,
              let luma = CVPixelBufferGetBaseAddressOfPlane(image, 0), let chroma = CVPixelBufferGetBaseAddressOfPlane(image, 1),
              let r = Readback.clamp(rect, width: CVPixelBufferGetWidthOfPlane(image, 0),
                                     height: CVPixelBufferGetHeightOfPlane(image, 0)) else { return nil }
        let pixels = Readback.copyNV12(luma: UnsafeRawPointer(luma), lumaStride: CVPixelBufferGetBytesPerRowOfPlane(image, 0),
                                       chroma: UnsafeRawPointer(chroma), chromaStride: CVPixelBufferGetBytesPerRowOfPlane(image, 1),
                                       rect: r)
        return ReadbackMsg(epoch: epoch, seq: seq, format: full ? Readback.formatFullRange : Readback.formatVideoRange,
                           x: UInt16(r.x), y: UInt16(r.y), w: UInt16(r.w), h: UInt16(r.h), pixels: pixels)
    }

    /// 画面中心 16×16 像素的亮度均值（只读亮度面的 256 个字节）。
    static func centerLuma(_ image: CVImageBuffer) -> UInt8? {
        CVPixelBufferLockBaseAddress(image, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddressOfPlane(image, 0) else { return nil }
        let w = CVPixelBufferGetWidthOfPlane(image, 0), h = CVPixelBufferGetHeightOfPlane(image, 0)
        let stride = CVPixelBufferGetBytesPerRowOfPlane(image, 0)
        guard w >= 16, h >= 16 else { return nil }
        let p = base.assumingMemoryBound(to: UInt8.self)
        var sum = 0
        for y in (h / 2 - 8)..<(h / 2 + 8) {
            for x in (w / 2 - 8)..<(w / 2 + 8) { sum += Int(p[y * stride + x]) }
        }
        return UInt8(sum / 256)
    }
}
