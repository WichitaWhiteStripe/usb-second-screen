import UIKit
import AVFoundation

@UIApplicationMain
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        application.isIdleTimerDisabled = true
        window = UIWindow(frame: UIScreen.main.bounds)
        window?.rootViewController = ViewController()
        window?.makeKeyAndVisible()
        return true
    }
}

final class ViewController: UIViewController, ServerDelegate {
    private let server = Server()
    private let decoder = VideoDecoder()
    private let videoLayer = AVSampleBufferDisplayLayer()
    private let dot = CALayer()
    private let status = UILabel()
    private let sendQueue = DispatchQueue(label: "control.send")  // 所有发往电脑的消息都从这里发，主线程和解码线程不碰 socket
    private var lastStats = CACurrentMediaTime()
    private var videoSize = CGSize(width: 1600, height: 1200)  // 只在主线程读写
    /// 握手里不会变的字段：viewDidLoad 里（server.start() 之前）取一次，之后只读，网络线程直接拿。
    /// 不在握手时回主线程取：握手耗时不能取决于主线程忙不忙（电脑端只等 1 秒）。
    private var helloFields: [String: Any] = [:]

    override var prefersStatusBarHidden: Bool { return true }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        videoLayer.videoGravity = .resizeAspect
        view.layer.addSublayer(videoLayer)
        dot.bounds = CGRect(x: 0, y: 0, width: 14, height: 14)
        dot.cornerRadius = 7
        dot.backgroundColor = UIColor.white.cgColor
        dot.borderColor = UIColor.black.cgColor
        dot.borderWidth = 2
        dot.isHidden = true
        view.layer.addSublayer(dot)
        status.textColor = .white
        status.font = UIFont.systemFont(ofSize: 22, weight: .medium)
        status.textAlignment = .center
        status.text = "启动中"
        view.addSubview(status)
        decoder.onFrame = { [weak self] out in self?.decoded(out) }
        decoder.onNeedKeyframe = { [weak self] reason, code, epoch in
            guard let self = self else { return }
            self.sendQueue.async { self.server.sendControl(Wire.keyframe(reason: reason, code: code, epoch: epoch)) }
        }
        helloFields = ViewController.readHelloFields()
        server.delegate = self
        server.start()
        let link = CADisplayLink(target: self, selector: #selector(tick(_:)))
        link.add(to: .main, forMode: .common)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        videoLayer.frame = view.bounds
        status.frame = CGRect(x: 0, y: view.bounds.midY - 20, width: view.bounds.width, height: 40)
    }

    /// 每秒把解码统计发回电脑写日志
    @objc private func tick(_ link: CADisplayLink) {
        let now = link.timestamp
        guard now - lastStats >= 1 else { return }
        lastStats = now
        let s = decoder.takeStats()
        let fields: [String: Any] = [
            "decode_fps": s.fps, "decode_errors": s.errors,
            "decode_ms_avg": (s.avgMs * 100).rounded() / 100, "decode_ms_max": (s.maxMs * 100).rounded() / 100,
            "dropped": s.dropped, "last_error": s.lastError, "inflight_max": s.inflightMax,
        ]
        sendQueue.async { [server] in server.sendControl(Wire.stats(fields)) }
    }

    // MARK: 解码输出（VideoToolbox 的线程）

    private func decoded(_ out: VideoDecoder.Output) {
        var fmt: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: out.image, formatDescriptionOut: &fmt)
        var sample: CMSampleBuffer?
        if let f = fmt {
            var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: .invalid, decodeTimeStamp: .invalid)
            CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: out.image, formatDescription: f,
                                                     sampleTiming: &timing, sampleBufferOut: &sample)
        }
        if let sb = sample, let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: true), CFArrayGetCount(arr) > 0 {
            let dict = unsafeBitCast(CFArrayGetValueAtIndex(arr, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(dict, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                                 Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
        }
        let ready = sample
        DispatchQueue.main.async {
            var tPresent: UInt64 = 0  // 没显示的帧回报 0
            if let sb = ready {
                if self.videoLayer.status == .failed { self.videoLayer.flush() }
                self.videoLayer.enqueue(sb)
                tPresent = nowUs()
            }
            let ack = Wire.ack(epoch: out.epoch, seq: out.seq, tRecv: out.tRecv, tDecoded: out.tDecoded, tPresent: tPresent)
            self.sendQueue.async { [server = self.server] in server.sendControl(ack) }
        }
    }

    // MARK: ServerDelegate（网络线程）

    func serverStateChanged(_ text: String) {
        DispatchQueue.main.async { self.status.text = text; self.status.isHidden = text.isEmpty }
    }

    func serverHelloFields() -> [String: Any] { return helloFields }

    /// 只在主线程调用（用到 UIScreen、UIDevice）。
    private static func readHelloFields() -> [String: Any] {
        var sys = utsname()
        uname(&sys)
        let model = withUnsafeBytes(of: &sys.machine) { String(cString: $0.bindMemory(to: CChar.self).baseAddress!) }
        let px = UIScreen.main.nativeBounds.size
        return [
            "model": model, "wifi_ip": "", "features": [String](),
            "build": Bundle.main.object(forInfoDictionaryKey: "USBBuild") as? String ?? "dev",
            "os": UIDevice.current.systemVersion,
            "screen": [Int(max(px.width, px.height)), Int(min(px.width, px.height))],
            "refresh": UIScreen.main.maximumFramesPerSecond,
        ]
    }

    func serverControlUp() { decoder.reset() }

    func serverControlDown() {
        decoder.reset()  // 先等在解码中的帧都交完（它们的入队排在下面这次清屏之前），清掉的画面才不会被迟到的帧补回来
        DispatchQueue.main.async {
            self.videoLayer.flushAndRemoveImage()  // 断开时清掉旧画面
            self.dot.isHidden = true
        }
    }

    /// 收到就画：坐标换算到视频实际显示区域（4:3 铺满时就是整个屏幕）
    func serverCursor(_ c: CursorMsg) {
        DispatchQueue.main.async {
            let r = AVMakeRect(aspectRatio: self.videoSize, insideRect: self.view.bounds)
            let p = CGPoint(x: r.minX + CGFloat(c.x) * r.width, y: r.minY + CGFloat(c.y) * r.height)
            guard p.x.isFinite, p.y.isFinite else { return }  // 非有限数的位置交给图层会抛异常
            CATransaction.begin(); CATransaction.setDisableActions(true)
            self.dot.isHidden = !c.visible
            self.dot.position = p
            CATransaction.commit()
        }
    }

    func serverMeasure(_ m: MeasureMsg) {}  // 亮度探测在下一个任务里接上

    func serverConfig(_ c: ConfigMsg) {
        decoder.configure(c)
        DispatchQueue.main.async {
            if c.width > 0, c.height > 0 { self.videoSize = CGSize(width: Int(c.width), height: Int(c.height)) }
            self.videoLayer.flushAndRemoveImage()  // 新世代：旧画面不可靠，等这一世代的完整帧
        }
    }

    func serverFrame(_ f: FrameMsg, tRecv: UInt64) { decoder.decode(f, tRecv: tRecv) }
}
