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
    private var lastStats = CACurrentMediaTime()
    private let sendQueue = DispatchQueue(label: "stats.send")

    override var prefersStatusBarHidden: Bool { true }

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
        decoder.onFrame = { [weak self] image in self?.enqueue(image) }
        decoder.onNeedKeyframe = { [weak self] in
            guard let self = self else { return }
            self.sendQueue.async { self.server.send(type: .keyframe, payload: Data()) }
        }
        server.delegate = self
        server.start()
        let link = CADisplayLink(target: self, selector: #selector(tick))
        link.add(to: .main, forMode: .common)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        videoLayer.frame = view.bounds
        status.frame = CGRect(x: 0, y: view.bounds.midY - 20, width: view.bounds.width, height: 40)
    }

    /// 每秒把解码统计发回电脑写日志
    @objc private func tick() {
        let now = CACurrentMediaTime()
        guard now - lastStats >= 1 else { return }
        lastStats = now
        let s = decoder.takeStats()
        let json = String(format: "{\"decode_fps\":%d,\"decode_errors\":%d,\"decode_ms_avg\":%.2f,\"decode_ms_max\":%.2f,\"dropped\":%d,\"last_error\":%d}", s.fps, s.errors, s.avgMs, s.maxMs, s.dropped, s.lastError)
        sendQueue.async { [server] in server.send(type: .stats, payload: Data(json.utf8)) }
    }

    private func enqueue(_ image: CVImageBuffer) {
        var fmt: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: image, formatDescriptionOut: &fmt)
        guard let f = fmt else { return }
        var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: .invalid, decodeTimeStamp: .invalid)
        var sample: CMSampleBuffer?
        CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: image, formatDescription: f,
                                                 sampleTiming: &timing, sampleBufferOut: &sample)
        guard let sb = sample else { return }
        if let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: true), CFArrayGetCount(arr) > 0 {
            let dict = unsafeBitCast(CFArrayGetValueAtIndex(arr, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(dict, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                                 Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
        }
        DispatchQueue.main.async {
            if self.videoLayer.status == .failed { self.videoLayer.flush() }
            self.videoLayer.enqueue(sb)
        }
    }

    // MARK: ServerDelegate（网络线程）
    func serverStateChanged(_ text: String) {
        DispatchQueue.main.async {
            self.status.text = text; self.status.isHidden = text.isEmpty
            if text.hasPrefix("连接断开") { self.videoLayer.flushAndRemoveImage(); self.dot.isHidden = true }
        }
    }

    /// 收到就画：坐标换算到视频实际显示区域（4:3 铺满时就是整个屏幕）
    func serverCursor(x: Float, y: Float, visible: Bool) {
        DispatchQueue.main.async {
            let r = AVMakeRect(aspectRatio: CGSize(width: 1600, height: 1200), insideRect: self.view.bounds)
            CATransaction.begin(); CATransaction.setDisableActions(true)
            self.dot.isHidden = !visible
            self.dot.position = CGPoint(x: r.minX + CGFloat(x) * r.width, y: r.minY + CGFloat(y) * r.height)
            CATransaction.commit()
        }
    }

    func serverVideo(_ data: Data) { decoder.decode(accessUnit: data) }
}
