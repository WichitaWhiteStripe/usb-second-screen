import AVFoundation
import CoreMedia
import CoreVideo
import Metal
import QuartzCore

/// 一条上屏的路：拿到解码出来的一帧，让它显示出来。都只在主线程用。
protocol Presenter: AnyObject {
    /// 放进视图里的那个图层
    var layer: CALayer { get }
    /// 显示一帧。target 是这一帧的目标显示时刻（秒，和 CACurrentMediaTime 同一时基）。交不出去返回 false。
    func show(_ image: CVImageBuffer, target: CFTimeInterval) -> Bool
    /// 清掉画面（断开、暂停、新世代）
    func clear()
    /// 视图大小或画面分辨率变了
    func layout(bounds: CGRect, videoSize: CGSize)
}

enum Presenters {
    /// 最近一次失败的原因（某条路造不出来、某一帧画不出来）。App 每秒取走，放进统计的 display_error，
    /// 电脑端日志里就看得到 iPad 上为什么没按请求的方式显示。只在主线程碰。
    private static var lastError: String?
    static func fail(_ text: String) { lastError = text }
    static func takeError() -> String? {
        defer { lastError = nil }
        return lastError
    }

    /// 按显示方式造一条上屏的路；这台设备上造不出来（或这个版本还没有）返回 nil，调用方退回系统视频图层。
    static func make(_ kind: DisplayKind) -> Presenter? {
        switch kind {
        case .immediate, .layer: return SampleLayerPresenter(timed: false)
        case .timed: return SampleLayerPresenter(timed: true)
        case .contents: return ContentsPresenter()
        case .metal: return MetalPresenter()
        }
    }
}

/// 系统的视频图层（AVSampleBufferDisplayLayer）。
/// timed 为 false：每帧标「立即显示」，什么时候交就什么时候排上去（里程碑 1、2 的做法）。
/// timed 为 true：帧带目标显示时刻，图层按主机时钟在那个时刻换画面（规格 8.2 候选三）。
final class SampleLayerPresenter: Presenter {
    private let videoLayer = AVSampleBufferDisplayLayer()
    private let timed: Bool
    var layer: CALayer { return videoLayer }

    init(timed: Bool) {
        self.timed = timed
        videoLayer.videoGravity = .resizeAspect
        guard timed else { return }
        // 图层的时间轴接到主机时钟上、从现在起按 1 倍速走：帧的显示时刻就能直接写刷新回调给的目标时刻
        // （主机时钟和 CACurrentMediaTime 是同一个时基〔未核实，上机看 timed 的延迟数字是否合理〕）
        let host = CMClockGetHostTimeClock()
        var tb: CMTimebase?
        CMTimebaseCreateWithMasterClock(allocator: kCFAllocatorDefault, masterClock: host, timebaseOut: &tb)
        if let tb = tb {
            CMTimebaseSetTime(tb, time: CMClockGetTime(host))
            CMTimebaseSetRate(tb, rate: 1)
            videoLayer.controlTimebase = tb
        }
    }

    func show(_ image: CVImageBuffer, target: CFTimeInterval) -> Bool {
        var fmt: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: image, formatDescriptionOut: &fmt)
        guard let f = fmt else { return false }
        let pts = timed ? CMTime(seconds: target, preferredTimescale: 1_000_000) : CMTime.invalid
        var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: pts, decodeTimeStamp: .invalid)
        var sample: CMSampleBuffer?
        CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: image, formatDescription: f,
                                                 sampleTiming: &timing, sampleBufferOut: &sample)
        guard let sb = sample else { return false }
        if !timed, let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: true), CFArrayGetCount(arr) > 0 {
            let dict = unsafeBitCast(CFArrayGetValueAtIndex(arr, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(dict, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                                 Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
        }
        if videoLayer.status == .failed { videoLayer.flush() }
        videoLayer.enqueue(sb)
        return true
    }

    func clear() { videoLayer.flushAndRemoveImage() }

    func layout(bounds: CGRect, videoSize: CGSize) { videoLayer.frame = bounds }
}

/// 画面按原比例放进视图后占的矩形（4:3 的画面在这台 iPad 上就是整个屏幕）。
private func fitted(_ videoSize: CGSize, in bounds: CGRect) -> CGRect {
    guard videoSize.width > 0, videoSize.height > 0 else { return bounds }
    return AVMakeRect(aspectRatio: videoSize, insideRect: bounds)
}

/// （可选项：上机时排在 Metal 之后，时间不够可以不测。）
/// 规格 8.2 候选二：把解码结果背后的那块显存（IOSurface）直接设成普通图层的内容，不经系统的视频图层，也不自己画。
/// 转色由系统合成器做，按画面上带的色彩标记来（解码器那边已经按画面配置标好）。
/// 〔未核实〕这台设备上 4:2:0 双平面的 IOSurface 能不能直接当图层内容、颜色对不对：上机看截图和回传。
final class ContentsPresenter: Presenter {
    private let imageLayer = CALayer()
    /// 正在显示的那一帧：拿着它直到下一帧换上或清掉，解码器的缓冲池就不会在它还在屏幕上时拿去复用
    private var current: CVImageBuffer?
    var layer: CALayer { return imageLayer }

    init() {
        imageLayer.isOpaque = true
        imageLayer.contentsGravity = .resize
        imageLayer.magnificationFilter = .linear
        imageLayer.minificationFilter = .linear
    }

    func show(_ image: CVImageBuffer, target: CFTimeInterval) -> Bool {
        guard let surface = CVPixelBufferGetIOSurface(image)?.takeUnretainedValue() else {
            Presenters.fail("contents: 画面背后没有 IOSurface")
            return false
        }
        CATransaction.begin()
        CATransaction.setDisableActions(true)   // 换内容不要系统自带的渐变动画
        imageLayer.contents = surface
        CATransaction.commit()
        current = image
        return true
    }

    func clear() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        imageLayer.contents = nil
        CATransaction.commit()
        current = nil
    }

    func layout(bounds: CGRect, videoSize: CGSize) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        imageLayer.frame = fitted(videoSize, in: bounds)
        CATransaction.commit()
    }
}

/// 规格 8.2 候选一：自己用 Metal 画。解码结果的两个平面（亮度、色度）零拷贝成两张纹理，
/// 片元着色器按 YCbCr 的系数转成 RGB，画满一个可绘制对象后提交。里程碑 7 的图块合成要落在这条路上。
/// 这台设备不支持 Metal、或着色器编不过时 init 返回 nil，原因记进 Presenters.fail（电脑端日志里的 display_error）。
final class MetalPresenter: Presenter {
    private let metalLayer = CAMetalLayer()
    private let queue: MTLCommandQueue
    private let pipeline: MTLRenderPipelineState
    private var cache: CVMetalTextureCache?
    var layer: CALayer { return metalLayer }

    /// 一个盖满屏幕的三角形（不用顶点缓冲）；片元里按 YCbCr.shaderParams 的 8 个数转色。
    private static let shader = """
    #include <metal_stdlib>
    using namespace metal;
    struct VOut { float4 pos [[position]]; float2 uv; };
    vertex VOut vtx(uint vid [[vertex_id]]) {
        float2 p = float2((vid << 1) & 2, vid & 2);
        VOut o;
        o.pos = float4(p * 2.0 - 1.0, 0.0, 1.0);
        o.uv = float2(p.x, 1.0 - p.y);
        return o;
    }
    struct Params { float4 scale; float4 coef; };
    fragment float4 frag(VOut in [[stage_in]], texture2d<float> ytex [[texture(0)]], texture2d<float> ctex [[texture(1)]],
                         constant Params &p [[buffer(0)]]) {
        constexpr sampler s(filter::linear, address::clamp_to_edge);
        float y = (ytex.sample(s, in.uv).r - p.scale.x) * p.scale.y;
        float2 c = (ctex.sample(s, in.uv + float2(p.scale.w, 0.0)).rg - 128.0 / 255.0) * p.scale.z;
        return float4(y + p.coef.x * c.y, y - p.coef.y * c.x - p.coef.z * c.y, y + p.coef.w * c.x, 1.0);
    }
    """

    init?() {
        guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue() else {
            Presenters.fail("metal: 没有可用的 Metal 设备")
            return nil
        }
        let pipeline: MTLRenderPipelineState
        do {
            let library = try device.makeLibrary(source: MetalPresenter.shader, options: nil)
            let desc = MTLRenderPipelineDescriptor()
            desc.vertexFunction = library.makeFunction(name: "vtx")
            desc.fragmentFunction = library.makeFunction(name: "frag")
            desc.colorAttachments[0].pixelFormat = .bgra8Unorm
            pipeline = try device.makeRenderPipelineState(descriptor: desc)
        } catch {
            Presenters.fail("metal: 着色器或渲染管线建不起来：\(error)")
            return nil
        }
        var cache: CVMetalTextureCache?
        let made = CVMetalTextureCacheCreate(kCFAllocatorDefault, nil, device, nil, &cache)
        guard made == kCVReturnSuccess, cache != nil else {
            Presenters.fail("metal: 纹理缓存建不起来（\(made)）")
            return nil
        }
        self.queue = queue
        self.pipeline = pipeline
        self.cache = cache
        metalLayer.device = device
        metalLayer.pixelFormat = .bgra8Unorm
        metalLayer.framebufferOnly = true
        metalLayer.isOpaque = true
        metalLayer.magnificationFilter = .linear
        metalLayer.isHidden = true   // 画出第一帧之前不露出没初始化的内容
    }

    func show(_ image: CVImageBuffer, target: CFTimeInterval) -> Bool {
        guard let cache = cache else {
            Presenters.fail("metal: 纹理缓存没有了")
            return false
        }
        guard CVPixelBufferGetPlaneCount(image) == 2 else {
            Presenters.fail("metal: 画面不是双平面（平面数 \(CVPixelBufferGetPlaneCount(image))）")
            return false
        }
        let w = CVPixelBufferGetWidthOfPlane(image, 0), h = CVPixelBufferGetHeightOfPlane(image, 0)
        let size = CGSize(width: w, height: h)
        if metalLayer.drawableSize != size { metalLayer.drawableSize = size }   // 可绘制对象和画面一样大：原生分辨率时一比一
        var yRef: CVMetalTexture?, cRef: CVMetalTexture?
        let sy = CVMetalTextureCacheCreateTextureFromImage(kCFAllocatorDefault, cache, image, nil, .r8Unorm, w, h, 0, &yRef)
        let sc = CVMetalTextureCacheCreateTextureFromImage(kCFAllocatorDefault, cache, image, nil, .rg8Unorm,
                                                           CVPixelBufferGetWidthOfPlane(image, 1), CVPixelBufferGetHeightOfPlane(image, 1), 1, &cRef)
        guard let yr = yRef, let cr = cRef, let yTex = CVMetalTextureGetTexture(yr), let cTex = CVMetalTextureGetTexture(cr) else {
            Presenters.fail("metal: 画面转不成纹理（亮度 \(sy)，色度 \(sc)）")
            return false
        }
        guard let drawable = metalLayer.nextDrawable(), let cmd = queue.makeCommandBuffer() else {
            Presenters.fail("metal: 拿不到可绘制对象或命令缓冲")
            return false
        }
        let pass = MTLRenderPassDescriptor()
        pass.colorAttachments[0].texture = drawable.texture
        pass.colorAttachments[0].loadAction = .dontCare
        pass.colorAttachments[0].storeAction = .store
        guard let enc = cmd.makeRenderCommandEncoder(descriptor: pass) else {
            Presenters.fail("metal: 建不了渲染编码器")
            return false
        }
        // 范围看解码输出的像素格式，矩阵看画面上的标记（画面配置说 BT.709 时解码器那边已经标上；没标按 BT.601）
        let full = CVPixelBufferGetPixelFormatType(image) == kCVPixelFormatType_420YpCbCr8BiPlanarFullRange
        let matrix = CVBufferGetAttachment(image, kCVImageBufferYCbCrMatrixKey, nil)?.takeUnretainedValue()
        let bt709 = matrix.map { CFEqual($0, kCVImageBufferYCbCrMatrix_ITU_R_709_2) } ?? false
        let params = YCbCr.shaderParams(bt709: bt709, fullRange: full, lumaWidth: w)
        enc.setRenderPipelineState(pipeline)
        enc.setFragmentTexture(yTex, index: 0)
        enc.setFragmentTexture(cTex, index: 1)
        params.withUnsafeBytes { enc.setFragmentBytes($0.baseAddress!, length: $0.count, index: 0) }
        enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
        enc.endEncoding()
        cmd.addCompletedHandler { _ in _ = (yr, cr, image) }   // 显卡画完之前，纹理和它背后的画面不能放
        cmd.present(drawable)
        cmd.commit()
        if metalLayer.isHidden {
            CATransaction.begin()
            CATransaction.setDisableActions(true)
            metalLayer.isHidden = false
            CATransaction.commit()
        }
        return true
    }

    func clear() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        metalLayer.isHidden = true
        CATransaction.commit()
    }

    func layout(bounds: CGRect, videoSize: CGSize) {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        metalLayer.frame = fitted(videoSize, in: bounds)
        CATransaction.commit()
    }
}
