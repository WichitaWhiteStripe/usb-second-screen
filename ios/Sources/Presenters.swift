import AVFoundation
import CoreMedia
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
    /// 按显示方式造一条上屏的路；这台设备上造不出来（或这个版本还没有）返回 nil，调用方退回系统视频图层。
    static func make(_ kind: DisplayKind) -> Presenter? {
        switch kind {
        case .immediate, .layer: return SampleLayerPresenter(timed: false)
        case .timed: return SampleLayerPresenter(timed: true)
        case .contents, .metal: return nil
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
