import UIKit
import AVFoundation

@UIApplicationMain
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private let root = ViewController()

    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        application.isIdleTimerDisabled = true
        window = UIWindow(frame: UIScreen.main.bounds)
        window?.rootViewController = root
        window?.makeKeyAndVisible()
        return true
    }

    func applicationWillResignActive(_ application: UIApplication) { root.pause(application) }
    func applicationDidBecomeActive(_ application: UIApplication) { root.resume() }
}

final class ViewController: UIViewController, ServerDelegate {
    private let server = Server()
    private let decoder = VideoDecoder()
    private var presenter: Presenter = SampleLayerPresenter(timed: false)  // 当前这条上屏的路；每个控制会话按握手里的选项换
    private var display = DisplayOptions.standard                          // 实际生效的显示方式
    private let dot = CALayer()
    private let status = UILabel()      // 屏幕中间的连接状态
    private let recovering = UILabel()  // 角落的小提示：已连上，但这一轮的第一帧还没到
    private let sendQueue = DispatchQueue(label: "control.send")  // 所有发往电脑的消息都从这里发，主线程和解码线程不碰 socket
    private static let invalidSessionCode: Int32 = -12903        // kVTInvalidSessionErr
    private static let invalidSessionGrace = 0.15                // 秒；里程碑 1 实测解码器报错比「暂停」早约 7 ms
    // 按刷新节拍显示（规格 8.2）：解完的帧先排队，每个刷新周期显示最旧的一帧；不按节拍就是「解完马上交给图层」。
    // 按不按节拍、最多排几帧（超过就丢最旧的，额外延迟约一帧）、走哪条路上屏，都由 DisplayOptions 定：
    // 电脑在握手里指定，applyDisplay 生效；presenter 和 display 只在主线程碰

    // 以下只在主线程读写
    private var paused = false                // 不在前台（已发过「暂停」）
    private var awaitingFrame = false         // 已连上，但这一轮的第一帧还没显示
    private var roundStarting = false         // 新会话或刚回到前台，首帧还没显示：这段不记节奏、不发统计
    private var resumeWaitSince: Double?      // 等首帧、控制连接在、画面连接不在，这个状态从何时起（或上次重发「恢复」的时刻）
    private var lastStats = CACurrentMediaTime()
    private var videoSize = CGSize(width: 1600, height: 1200)
    private var lumaHigh: Bool?               // 亮度探测：上一帧在中点之上还是之下
    private var pacer = FramePacer<VideoDecoder.Output>(capacity: DisplayOptions.standard.queue)  // 等着显示的帧，每个刷新周期取一帧
    private var lastTarget = 0.0              // 最近一次刷新回调给的目标显示时刻（秒）
    private var framePeriod = 1.0 / 60        // 刷新周期（秒）；和 lastTarget 一起推算不按节拍时一帧最早在哪个刷新时刻上屏

    private let statsLock = NSLock()          // 保护下面四个（解码线程、网络线程和主线程都会碰）
    private var pacing = PacingStats()
    private var pacedNow = DisplayOptions.standard.paced  // 现在按不按刷新节拍显示（解码线程记节奏时要知道）
    private var newFrames = 0                 // 只在关掉按节拍显示时用：上个刷新周期以来新解出的帧数
    private var pendingCursor: [UInt64] = []  // 上个刷新周期以来画过的光标消息的钩子时刻

    private let activeLock = NSLock()         // 保护 activeSince（主线程写，握手的网络线程读）
    private var activeSince: Double? = CACurrentMediaTime()  // 这一次回到前台的时刻；不在前台时为 nil

    /// 握手里不会变的字段：viewDidLoad 里（server.start() 之前）取一次，之后只读，网络线程直接拿。
    /// 不在握手时回主线程取：握手耗时不能取决于主线程忙不忙（电脑端只等 1 秒）。
    private var helloFields: [String: Any] = [:]

    override var prefersStatusBarHidden: Bool { return true }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        view.layer.addSublayer(presenter.layer)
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
        recovering.textColor = UIColor(white: 1, alpha: 0.7)
        recovering.font = UIFont.systemFont(ofSize: 13)
        recovering.text = "恢复中"
        recovering.isHidden = true
        view.addSubview(recovering)
        decoder.onFrame = { [weak self] out in self?.decoded(out) }
        decoder.onNeedKeyframe = { [weak self] reason, code, epoch in
            guard let self = self else { return }
            let send = { self.sendQueue.async { self.server.sendControl(Wire.keyframe(reason: reason, code: code, epoch: epoch)) } }
            if code == ViewController.invalidSessionCode {
                // 「解码会话已失效」多半是 App 正在失去前台：系统先收走了解码会话，「暂停」还没来得及发。
                // 等一小会儿再看：已经暂停了就不要完整帧（回到前台电脑本来就会开新世代）；没暂停再照常要
                DispatchQueue.main.asyncAfter(deadline: .now() + ViewController.invalidSessionGrace) {
                    if !self.paused { send() }
                }
            } else {
                send()
            }
        }
        decoder.onReadback = { [weak self] m in
            guard let self = self else { return }
            self.sendQueue.async { self.server.sendControl(Wire.readback(m)) }
        }
        helloFields = ViewController.readHelloFields()
        server.delegate = self
        server.start()
        let link = CADisplayLink(target: self, selector: #selector(tick(_:)))
        link.add(to: .main, forMode: .common)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        presenter.layout(bounds: view.bounds, videoSize: videoSize)
        status.frame = CGRect(x: 0, y: view.bounds.midY - 20, width: view.bounds.width, height: 40)
        recovering.frame = CGRect(x: 12, y: view.bounds.maxY - 28, width: 120, height: 20)
    }

    /// 只在主线程调用。
    private func setAwaitingFrame(_ on: Bool) {
        awaitingFrame = on
        recovering.isHidden = !on
    }

    /// 换显示方式（新的控制会话按握手里的选项来）。这台设备上造不出来的方式退回系统视频图层。
    /// 只在主线程调用；调用前排队的帧已经清空。
    private func applyDisplay(_ wanted: DisplayOptions) {
        if wanted == display { return }
        var effective = wanted
        var made = Presenters.make(wanted.kind)
        if made == nil {
            effective = DisplayOptions(kind: .layer, queue: wanted.queue)
            made = Presenters.make(.layer)
        }
        guard let next = made else { return }
        presenter.clear()
        presenter.layer.removeFromSuperlayer()
        presenter = next
        view.layer.insertSublayer(next.layer, at: 0)   // 垫在最底下：光标点和状态文字都在它上面
        next.layout(bounds: view.bounds, videoSize: videoSize)
        display = effective
        pacer = FramePacer<VideoDecoder.Output>(capacity: effective.queue)
        statsLock.lock(); pacedNow = effective.paced; statsLock.unlock()
    }

    /// 节奏统计从头记（新会话、回到前台）：否则第一条「帧间隔」会是断开或暂停的时长。任意线程。
    private func resetPacing() {
        statsLock.lock()
        pacing = PacingStats(); newFrames = 0; pendingCursor.removeAll()
        statsLock.unlock()
    }

    // MARK: 生命周期（规格 5.3）

    /// 即将失去前台：先在控制连接上说「暂停」（申请一小段后台时间把它发完），再丢掉解码会话和旧画面。
    func pause(_ app: UIApplication) {
        guard !paused else { return }
        paused = true
        activeLock.lock(); activeSince = nil; activeLock.unlock()
        // 后台任务的开始、结束、过期处理都在主线程；发送在 sendQueue（最多阻塞 200 ms，不能占主线程）
        var task = UIBackgroundTaskIdentifier.invalid
        task = app.beginBackgroundTask {
            if task != .invalid { app.endBackgroundTask(task); task = .invalid }
        }
        sendQueue.async { [server] in
            server.sendControl(Wire.pause(reason: 1))
            DispatchQueue.main.async {
                if task != .invalid { app.endBackgroundTask(task); task = .invalid }
            }
        }
        decoder.invalidate()
        dropPending(ack: true)                 // 排着没显示的帧不显示了，照「没显示」回报
        presenter.clear()
        setAwaitingFrame(server.hasControl)
        resumeWaitSince = nil
    }

    /// 回到前台：控制连接还在就说「恢复」；不在就等电脑连进来（握手里带上回到前台多久了）。
    func resume() {
        guard paused else { return }
        paused = false
        let now = CACurrentMediaTime()
        activeLock.lock(); activeSince = now; activeLock.unlock()
        lumaHigh = nil
        lastStats = now
        roundStarting = true                   // 到这一轮首帧显示之前不记节奏、不发统计
        resumeWaitSince = nil
        resetPacing()                          // 新的一轮统计：暂停的时长不算进帧间隔
        _ = pacer.takeStats()                  // 排队统计归零（队列在暂停时已清空，暂停期间到的帧不排队）
        _ = decoder.takeStats()                // 暂停期间攒下的解码计数不要
        decoder.checkStall(active: false)      // 「多久没解出帧」从现在算起
        server.resetClock()                    // 对时从头来
        setAwaitingFrame(server.hasControl)
        sendQueue.async { [server] in server.sendControl(Wire.resume()) }
    }

    // MARK: 每个刷新周期

    @objc private func tick(_ link: CADisplayLink) {
        let began = CACurrentMediaTime()
        defer {  // 主线程处理这个刷新周期花了多久（含显示一帧）
            let ms = (CACurrentMediaTime() - began) * 1000
            statsLock.lock(); pacing.tickTook(ms: ms); statsLock.unlock()
        }
        lastTarget = link.targetTimestamp
        if link.duration > 0 { framePeriod = link.duration }
        let now = link.timestamp
        if paused {
            // 不在前台：不记节奏、不发统计（这段时间没有画面，记下来只会被当成卡顿）
            if now - lastStats >= 1 { lastStats = now; decoder.checkStall(active: false) }
            return
        }
        resendResumeIfStuck(now)
        // 按刷新节拍显示：这个周期取最旧的一帧交给图层，最多一帧。这一轮的首帧也从这里出（它会把 roundStarting 放下）
        var shown = 0
        let next = pacer.pop()
        // 队列长期多垫着一帧时裁掉的最旧那帧：没显示，回报 0，不参与亮度探测
        if let old = next.trimmed { report(old, tPresent: 0, probe: false) }
        if let out = next.frame { present(out, target: link.targetTimestamp); shown = 1 }
        if roundStarting {
            // 新会话或刚回到前台，首帧还没显示：等画面的这一段不是卡顿，不记节奏、不发统计；该要完整帧照要
            statsLock.lock(); pendingCursor.removeAll(); statsLock.unlock()
            if now - lastStats >= 1 {
                lastStats = now
                decoder.checkStall(active: server.hasVideo)
                // 首帧一直画不出来（每帧都交不出去）时走不到 sendStats：失败原因在这里单发一条，只带显示方式和原因
                if let e = Presenters.takeError() {
                    let fields: [String: Any] = ["display": display.label, "display_error": e]
                    sendQueue.async { [server] in server.sendControl(Wire.stats(fields)) }
                }
            }
            return
        }
        let offset = server.clockOffsetUs
        // 这个周期的目标显示时刻（iPad 时钟，微秒）；不是有限数或超出范围时为 nil
        let target = Int64(exactly: (link.targetTimestamp * 1_000_000).rounded())
        statsLock.lock()
        // 按节拍显示时记「这个周期换没换画面」（0 或 1）；关掉时 shown 恒为 0，记的是新解出的帧数
        let n = newFrames + shown; newFrames = 0
        pacing.tick(newFrames: n)
        if let offset = offset, let target = target {
            // 光标图层已改，最早在这个周期的目标时刻显示出来；换算到电脑时钟后减去钩子时刻。
            // 钩子时刻是线上来的，任何一步溢出就丢掉这个样本
            let (pcTarget, o1) = target.addingReportingOverflow(offset)
            if !o1 {
                for t in pendingCursor {
                    guard let hook = Int64(exactly: t) else { continue }
                    let (d, o2) = pcTarget.subtractingReportingOverflow(hook)
                    // 超过 1 秒的不是带内延迟（对时还没稳，或消息在别处压了很久）：不要
                    if !o2, d <= 1_000_000 { pacing.cursorDelay(ms: Double(d) / 1000) }
                }
            }
        }
        pendingCursor.removeAll()
        statsLock.unlock()
        guard now - lastStats >= 1 else { return }
        lastStats = now
        sendStats()
    }

    /// 「恢复」只发一次，丢了（或电脑端没当回事）画面就一直不来：
    /// 在等首帧、控制连接在、画面连接却不在的状态持续 2 秒，就重发一次，之后每 2 秒最多一次，
    /// 直到画面连接出现或首帧显示。电脑端没在暂停时收到「恢复」会直接忽略。只在前台、主线程调用。
    private func resendResumeIfStuck(_ now: Double) {
        guard awaitingFrame, server.hasControl, !server.hasVideo else { resumeWaitSince = nil; return }
        guard let since = resumeWaitSince else { resumeWaitSince = now; return }
        guard now - since >= 2 else { return }
        resumeWaitSince = now
        sendQueue.async { [server] in server.sendControl(Wire.resume()) }
    }

    /// 每秒把解码和显示节奏统计发回电脑写日志（字段名见规格 9.6）。只在前台、这一轮首帧显示之后调用。
    private func sendStats() {
        decoder.checkStall(active: server.hasVideo)
        let s = decoder.takeStats()
        statsLock.lock()
        pacing.inflight(s.inflightMax)
        var fields = pacing.take()
        statsLock.unlock()
        fields["decode_fps"] = s.fps
        fields["decode_errors"] = s.errors
        fields["decode_ms_avg"] = (s.avgMs * 100).rounded() / 100
        fields["decode_ms_max"] = (s.maxMs * 100).rounded() / 100
        let q = pacer.takeStats()
        fields["dropped"] = s.dropped + q.lateDrop                       // 排队超深丢掉的也算丢帧
        fields["queue_max"] = q.queueMax                                 // 这一秒等着显示的帧最多排了几帧
        fields["late_drop"] = q.lateDrop                                 // 这一秒因排队超深丢掉的帧数
        fields["queue_avg"] = (q.queueAvg * 100).rounded() / 100         // 这一秒各周期取帧前排着几帧，平均
        fields["display"] = display.label                                // 实际生效的显示方式和排队深度，如 "layer/2"
        fields["pong_us_max"] = server.takePongUsMax()                   // 这一秒发一条心跳应答最长花了多久（微秒）
        if let e = Presenters.takeError() { fields["display_error"] = e } // 请求的显示方式造不出来或画不出来：原因让电脑端看到
        fields["last_error"] = s.lastError
        fields["thermal"] = ProcessInfo.processInfo.thermalState.rawValue  // 0 正常、1 偏热、2 严重、3 危急
        if !s.vtMatrix.isEmpty { fields["vt_matrix"] = s.vtMatrix }      // 解码器自己标的色彩矩阵，核对颜色用
        sendQueue.async { [server] in server.sendControl(Wire.stats(fields)) }
    }

    // MARK: 解码输出（VideoToolbox 的线程）

    private func decoded(_ out: VideoDecoder.Output) {
        statsLock.lock()
        if !pacedNow { newFrames += 1 }
        pacing.frameArrived(at: CACurrentMediaTime())
        statsLock.unlock()
        // 包成样本、交给图层都在显示那一刻由 presenter 做（各条上屏的路要的东西不一样）
        DispatchQueue.main.async {
            // 没显示的帧（暂停期间到的、交不出去的）回报 0
            guard !self.paused else { self.report(out, tPresent: 0, probe: true); return }
            if self.display.paced {
                // 排队等下一个刷新周期；超深被挤掉的那帧没显示过，回报 0，也不参与亮度探测
                if let old = self.pacer.push(out) { self.report(old, tPresent: 0, probe: false) }
            } else {
                // 不按节拍：现在就交，它最早在此刻之后最近的那个刷新时刻上屏
                self.present(out, target: Vsync.next(after: CACurrentMediaTime(), lastTarget: self.lastTarget,
                                                     period: self.framePeriod))
            }
        }
    }

    // MARK: 显示与回报（主线程）

    /// 把一帧显示出来并回报。target 是它的目标显示时刻（秒）：按节拍显示时是这个刷新周期的目标时刻，
    /// 不按节拍时是交出去之后最近的那个刷新时刻。回报里的「提交显示」填的就是它（规格 4.1 甲），
    /// 不再是交给图层的那一刻；两者之差记进统计（present_lead_ms），旧数字靠它换算。只在前台调用。
    private func present(_ out: VideoDecoder.Output, target: CFTimeInterval) {
        guard presenter.show(out.image, target: target) else { report(out, tPresent: 0, probe: true); return }
        let handed = CACurrentMediaTime()
        let shownAt = max(target, handed)      // 交出去的时刻已经过了目标时刻（主线程晚了）：不能早于交出去
        statsLock.lock(); pacing.presented(leadMs: (shownAt - handed) * 1000); statsLock.unlock()
        let tPresent = shownAt.isFinite && shownAt > 0 ? UInt64(shownAt * 1_000_000) : nowUs()
        if awaitingFrame { setAwaitingFrame(false) }
        if roundStarting {  // 这一轮的首帧：从现在起照常记节奏、发统计
            roundStarting = false
            lastStats = CACurrentMediaTime()
        }
        report(out, tPresent: tPresent, probe: true)
    }

    /// 帧回报；tPresent 为 0 表示这帧没显示。probe 为 false 时不参与亮度探测（排队时被丢掉的帧）。
    private func report(_ out: VideoDecoder.Output, tPresent: UInt64, probe: Bool) {
        var messages = [Wire.ack(epoch: out.epoch, seq: out.seq, tRecv: out.tRecv, tDecoded: out.tDecoded, tPresent: tPresent)]
        if probe, let luma = out.luma {
            let high = luma >= 128
            if let was = lumaHigh, was != high {  // 亮度跨过中点：这一帧就是含翻转的那帧
                messages.append(Wire.luma(epoch: out.epoch, seq: out.seq, luma: luma, tRecv: out.tRecv,
                                          tDecoded: out.tDecoded, tPresent: tPresent))
            }
            lumaHigh = high
        }
        let toSend = messages
        sendQueue.async { [server] in toSend.forEach { server.sendControl($0) } }
    }

    /// 丢掉排着还没显示的帧。ack 为 true 时照「没显示」回报（电脑端按回报数未确认的帧）；
    /// 控制会话换了或断了时不回报：旧会话的回报不能发到新会话上。
    private func dropPending(ack: Bool) {
        for out in pacer.clear() where ack { report(out, tPresent: 0, probe: false) }
    }

    // MARK: ServerDelegate（网络线程）

    func serverStateChanged(_ text: String) {
        DispatchQueue.main.async { self.status.text = text; self.status.isHidden = text.isEmpty }
    }

    /// 缓存的字段加上「回到前台已多少毫秒」。不回主线程取；不在前台时不带 active_ms。
    func serverHelloFields() -> [String: Any] {
        var fields = helloFields
        activeLock.lock(); let since = activeSince; activeLock.unlock()
        if let since = since {
            let ms = (CACurrentMediaTime() - since) * 1000
            if ms >= 0, ms < 1e15 { fields["active_ms"] = Int(ms) }
        }
        return fields
    }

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

    /// 新的控制会话。可能是顶掉旧会话来的（那时旧会话不会再报 serverControlDown），所以这里把每样状态都重置一遍。
    func serverControlUp(_ peer: [String: Any]) {
        let wanted = DisplayOptions(hello: peer)   // 这次会话怎么显示；电脑没指定就是默认
        decoder.reset()
        decoder.probeLuma = false
        resetPacing()
        DispatchQueue.main.async {
            self.lumaHigh = nil
            self.dropPending(ack: false)           // 旧会话排着没显示的帧不要
            _ = self.pacer.takeStats()
            self.presenter.clear()                 // 被顶掉的旧会话留下的画面不留
            self.applyDisplay(wanted)              // 排队的帧已清空，这时换显示方式
            self.setAwaitingFrame(true)
            self.roundStarting = true              // 首帧显示前不记节奏、不发统计
            self.resumeWaitSince = nil
            _ = self.decoder.takeStats()           // 上一个会话攒下的解码计数不要
            self.lastStats = CACurrentMediaTime()
            // 电脑在 iPad 不在前台时连了进来：它不知道这边暂停着，补说一次
            if self.paused { self.sendQueue.async { [server = self.server] in server.sendControl(Wire.pause(reason: 1)) } }
        }
    }

    func serverControlDown() {
        decoder.reset()  // 先等在解码中的帧都交完（它们的入队排在下面这次清屏之前），清掉的画面才不会被迟到的帧补回来
        decoder.probeLuma = false
        DispatchQueue.main.async {
            self.dropPending(ack: false)           // 排着没显示的帧不要，否则下个刷新周期又把旧画面补回来
            self.presenter.clear()                 // 断开时清掉旧画面
            self.dot.isHidden = true
            self.lumaHigh = nil
            self.setAwaitingFrame(false)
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
            guard !self.paused else { return }  // 不在前台时画了也看不到，不计延迟
            self.statsLock.lock()
            if self.pendingCursor.count < 256 { self.pendingCursor.append(c.t) }  // 一个刷新周期里到不了这么多
            self.statsLock.unlock()
        }
    }

    func serverMeasure(_ m: MeasureMsg) {
        if m.mode == 2 {  // 回传一块：下一帧回一次，不动亮度探测的开关
            if let rect = m.rect { decoder.armReadback(rect) }
            return
        }
        decoder.probeLuma = m.mode == 1
        DispatchQueue.main.async { self.lumaHigh = nil }
    }

    func serverConfig(_ c: ConfigMsg) {
        decoder.configure(c)
        DispatchQueue.main.async {
            if c.width > 0, c.height > 0 { self.videoSize = CGSize(width: Int(c.width), height: Int(c.height)) }
            self.presenter.layout(bounds: self.view.bounds, videoSize: self.videoSize)
            self.dropPending(ack: true)            // 旧世代排着没显示的帧不显示了
            self.presenter.clear()                 // 新世代：旧画面不可靠，等这一世代的完整帧
            self.setAwaitingFrame(true)
        }
    }

    func serverFrame(_ f: FrameMsg, tRecv: UInt64) { decoder.decode(f, tRecv: tRecv) }
}
