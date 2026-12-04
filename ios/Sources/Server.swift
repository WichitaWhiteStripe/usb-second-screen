import Foundation
import QuartzCore

/// 本端单调时钟的微秒数。和 CADisplayLink 的时间戳同一个时基。
func nowUs() -> UInt64 { return UInt64(CACurrentMediaTime() * 1_000_000) }

protocol ServerDelegate: AnyObject {
    /// 状态文字（任意线程）；空串表示控制连接已建立
    func serverStateChanged(_ text: String)
    /// 本端握手里除 protocol、role 之外的字段（任意线程）
    func serverHelloFields() -> [String: Any]
    /// 控制连接握手完成 / 结束（控制读线程）。peer 是电脑发来的握手内容（里面可能带显示方式的选项）
    func serverControlUp(_ peer: [String: Any])
    func serverControlDown()
    func serverCursor(_ c: CursorMsg)
    func serverMeasure(_ m: MeasureMsg)
    /// 画面连接上的消息（画面读线程）
    func serverConfig(_ c: ConfigMsg)
    func serverFrame(_ f: FrameMsg, tRecv: UInt64)
}

/// 一条连接：整条消息加锁发送，读线程独占接收。
final class Connection {
    let fd: Int32
    private let lock = NSLock()
    private var isOpen = true

    init(fd: Int32) { self.fd = fd }

    /// 发一条完整消息。超时且一个字节都没发出就丢掉这条；半截写入会让流错位，直接断开。
    func send(_ message: Data) {
        lock.lock(); defer { lock.unlock() }
        guard isOpen else { return }
        message.withUnsafeBytes { (raw: UnsafeRawBufferPointer) in
            var off = 0
            while off < message.count {
                let n = Darwin.send(fd, raw.baseAddress! + off, message.count - off, 0)
                if n < 0 && errno == EINTR { continue }  // 被信号打断：重试，不当断线
                if n <= 0 {
                    if off > 0 || (errno != EAGAIN && errno != EWOULDBLOCK) { shutdown(fd, SHUT_RDWR) }
                    return
                }
                off += n
            }
        }
    }

    /// 让读线程从 recv 里醒来并结束；真正的 close 由读线程在退出时做。
    func shutdownNow() {
        lock.lock(); defer { lock.unlock() }
        if isOpen { shutdown(fd, SHUT_RDWR) }
    }

    func closeNow() {
        lock.lock(); defer { lock.unlock() }
        if isOpen { isOpen = false; close(fd) }
    }

    func setReceiveTimeout(seconds: Int) {
        var tv = timeval(tv_sec: seconds, tv_usec: 0)
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
    }

    private func readExactly(_ count: Int) -> Data? {
        var data = Data(count: count)
        var off = 0
        let ok = data.withUnsafeMutableBytes { (raw: UnsafeMutableRawBufferPointer) -> Bool in
            while off < count {
                let n = recv(fd, raw.baseAddress! + off, count - off, 0)
                if n < 0 && errno == EINTR { continue }  // 被信号打断：重试，不当断线
                if n <= 0 { return false }
                off += n
            }
            return true
        }
        return ok ? data : nil
    }

    /// 对端是否已经关掉了连接（不阻塞、不取走数据）。只在读线程里调用。
    /// recv 返回 0 才算已关；暂时没有数据（EAGAIN）或对端已经发来后续数据都算连接还活着。
    func peerClosed() -> Bool {
        var b: UInt8 = 0
        while true {
            let n = recv(fd, &b, 1, MSG_PEEK | MSG_DONTWAIT)
            if n < 0 && errno == EINTR { continue }
            return n == 0
        }
    }

    /// 读一条完整消息；连接断开、接收超时、长度超过上限都返回 nil（调用方随即结束这条连接）。
    func readMessage() -> (type: UInt8, payload: Data)? {
        guard let h = readExactly(Wire.headerSize), let head = Wire.header(h), head.length <= Wire.maxLength else { return nil }
        guard let p = head.length > 0 ? readExactly(head.length) : Data() else { return nil }
        return (head.type, p)
    }
}

/// 监听 27100。每条连接一个读线程，按握手里的 role 分成控制连接和画面连接；新会话顶掉旧会话。
final class Server {
    static let port: UInt16 = 27100
    weak var delegate: ServerDelegate?

    private let stateLock = NSLock()   // 保护下面七个
    private var session: String?
    private var control: Connection?
    private var video: Connection?
    private var clock = ClockSync()
    private var clockValidFrom: UInt64 = 0  // 发出时刻早于它的心跳，应答回来不计入对时（见 resetClock）
    private var pingSeq: UInt32 = 0
    private var pongUsMax: UInt64 = 0       // 发一条心跳应答最长花了多久（微秒）；takePongUsMax 取走并清零
    /// 画面消息的交付（serverConfig / serverFrame）和会话切换互斥：
    /// 会话一换，旧画面连接上还在路上的配置和帧就不再交给解码器（否则旧世代号会盖住新会话的世代 1）。
    /// 控制连接的登记 / 注销和随之的 serverControlUp / serverControlDown、状态文字在同一段里做完，
    /// 所以旧会话的「断开」不会排到新会话的「建立」后面。
    /// 加锁顺序：先 videoGate 再 stateLock；delegate 的回调里不能再进 Server 里会拿 videoGate 的地方。
    private let videoGate = NSLock()

    func start() {
        Thread.detachNewThread { [weak self] in self?.acceptLoop() }
        Thread.detachNewThread { [weak self] in self?.pingLoop() }
    }

    /// 在控制连接上发一条消息；控制连接不在时丢弃。会阻塞到发完或 200 ms 超时，不要在主线程调用。
    func sendControl(_ message: Data) {
        stateLock.lock(); let c = control; stateLock.unlock()
        c?.send(message)
    }

    var hasControl: Bool {
        stateLock.lock(); defer { stateLock.unlock() }
        return control != nil
    }

    var hasVideo: Bool {
        stateLock.lock(); defer { stateLock.unlock() }
        return video != nil
    }

    /// 电脑时钟 − iPad 时钟（微秒）；还没对时返回 nil。
    var clockOffsetUs: Int64? {
        stateLock.lock(); defer { stateLock.unlock() }
        return clock.offsetUs
    }

    /// 上次调用以来，发一条心跳应答（从收到请求到发送调用返回）最长花了多少微秒；取走后清零。任意线程。
    /// 心跳往返变慢时用它分辨：是应答卡在了这条连接的发送上，还是慢在别处。
    func takePongUsMax() -> Int {
        stateLock.lock(); defer { stateLock.unlock() }
        let v = pongUsMax
        pongUsMax = 0
        return Int(min(v, UInt64(Int32.max)))
    }

    /// App 回到前台时调用（任意线程）：离开前台期间的对时样本作废，从头对时。
    /// 重置之前发出的心跳，应答这时才回来的也不计入（它的往返时间里含着离开前台的那一段）。
    func resetClock() {
        stateLock.lock(); defer { stateLock.unlock() }
        clock.reset()
        clockValidFrom = nowUs()
    }

    /// 心跳请求每秒一次，只在控制连接上；应答由对方发回，在 runControl 里处理。
    private func pingLoop() {
        while true {
            usleep(1_000_000)
            stateLock.lock()
            let c = control
            pingSeq &+= 1
            let seq = pingSeq
            stateLock.unlock()
            c?.send(Wire.ping(seq: seq, t: nowUs()))
        }
    }

    /// 创建监听 socket；失败返回 -1（调用方稍后重试）
    private func makeListener() -> Int32 {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        if fd < 0 { return -1 }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = Server.port.bigEndian
        addr.sin_addr.s_addr = INADDR_ANY
        let bound = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
        if bound != 0 || listen(fd, 4) != 0 { close(fd); return -1 }
        return fd
    }

    private func acceptLoop() {
        var yes: Int32 = 1
        var listenFD: Int32 = -1
        while true {
            // 进后台后系统可能收走监听 socket：失效就重建
            while listenFD < 0 {
                listenFD = makeListener()
                if listenFD < 0 {
                    delegate?.serverStateChanged("监听端口 \(Server.port) 失败 errno=\(errno)，重试中")
                    usleep(500_000)
                }
            }
            if !hasControl { delegate?.serverStateChanged("等待电脑连接") }
            var failures = 0
            while true {
                let fd = accept(listenFD, nil, nil)
                if fd < 0 {
                    failures += 1
                    // 明确的失效错误，或者连续失败 10 次（约 1 秒）：重建监听
                    if errno == EBADF || errno == ECONNABORTED || errno == EINVAL || errno == ENOTSOCK || failures >= 10 {
                        close(listenFD); listenFD = -1; break
                    }
                    usleep(100_000); continue
                }
                failures = 0
                setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, socklen_t(MemoryLayout<Int32>.size))
                setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout<Int32>.size))
                var tv = timeval(tv_sec: 0, tv_usec: 200_000)
                setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
                let conn = Connection(fd: fd)
                Thread.detachNewThread { [weak self] in
                    self?.serve(conn)
                    conn.closeNow()
                }
            }
        }
    }

    /// 握手阶段的提示。已有控制连接在用时不显示：别的连接握手失败不该盖在正常的画面上。
    private func notice(_ text: String) {
        if !hasControl { delegate?.serverStateChanged(text) }
    }

    /// 握手，然后按 role 进入对应的读循环；返回时这条连接已经结束。
    private func serve(_ conn: Connection) {
        conn.setReceiveTimeout(seconds: 1)  // 握手最多等 1 秒
        guard let first = conn.readMessage() else { return }
        guard first.type == Msg.hello.rawValue, let peer = Wire.parseHello(first.payload),
              let role = peer["role"] as? String, let sid = peer["session"] as? String else {
            // 第一条不是握手：电脑端是没有握手的旧版
            notice("请更新电脑端")
            return
        }
        // App 挂起期间电脑端每轮握手超时后关掉的连接会积在 accept 队列里，握手内容完好；
        // 回到前台再处理它们时不能当成新会话（否则会顶掉真正在用的会话）：对端已关就直接结束，什么都不发。
        if conn.peerClosed() { return }
        var mine = delegate?.serverHelloFields() ?? [:]
        mine["protocol"] = Wire.version
        mine["role"] = role
        conn.send(Wire.hello(mine))
        let theirs = peer["protocol"] as? Int ?? 0
        if theirs != Wire.version {
            conn.send(Wire.bye(reason: 1, text: "协议版本不一致"))
            notice(theirs < Wire.version ? "请更新电脑端" : "请更新 iPad App")
            return
        }
        switch role {
        case "control": runControl(conn, sid, peer)
        case "video": runVideo(conn, sid)
        default: break  // 不认识的用途（比如以后的 tiles）：关掉
        }
    }

    private func runControl(_ conn: Connection, _ sid: String, _ peer: [String: Any]) {
        conn.setReceiveTimeout(seconds: 3)  // 3 秒内控制连接上没收到任何消息就判定断线
        videoGate.lock()  // 等旧画面连接手上那条消息交付完；之后它的消息不再交付
        stateLock.lock()
        let oldControl = control, oldVideo = video
        session = sid; control = conn; video = nil
        clock.reset()
        stateLock.unlock()
        delegate?.serverControlUp(peer)
        delegate?.serverStateChanged("")
        videoGate.unlock()
        // 新的顶掉旧的：旧会话的全部连接关掉
        oldControl?.send(Wire.bye(reason: 2, text: "被新会话顶掉"))
        oldControl?.shutdownNow()
        oldVideo?.shutdownNow()
        loop: while let m = conn.readMessage() {
            switch Msg(rawValue: m.type) {
            case .ping?:
                if let p = Wire.parsePing(m.payload) {
                    let tRx = nowUs()
                    conn.send(Wire.pong(seq: p.seq, t: p.t, tRx: tRx))
                    let took = nowUs() &- tRx
                    stateLock.lock(); pongUsMax = max(pongUsMax, took); stateLock.unlock()
                }
            case .pong?:  // 应答不引出任何东西
                if let p = Wire.parsePong(m.payload) {
                    let now = nowUs()
                    stateLock.lock()
                    if p.t >= clockValidFrom { clock.onPong(tSend: p.t, tRxRemote: p.tRx, now: now) }
                    stateLock.unlock()
                }
            case .cursor?:
                // 坐标不是有限数（NaN、无穷大）的光标消息丢弃：交给图层会抛异常
                if let c = Wire.parseCursor(m.payload), c.x.isFinite, c.y.isFinite { delegate?.serverCursor(c) }
            case .measure?:
                if let me = Wire.parseMeasure(m.payload) { delegate?.serverMeasure(me) }
            case .bye?:
                break loop
            default:
                break  // 不认识的消息类型：跳过
            }
        }
        videoGate.lock()
        stateLock.lock()
        var orphan: Connection?
        let stillMine = control === conn
        if stillMine { control = nil; session = nil; orphan = video; video = nil }
        stateLock.unlock()
        if stillMine {  // 已被新会话顶掉的不报「断开」：新会话的「建立」已经报过了
            delegate?.serverControlDown()
            delegate?.serverStateChanged("连接断开，等待电脑重连")
        }
        videoGate.unlock()
        orphan?.shutdownNow()  // 控制连接断：整个会话结束，画面连接一并关掉
    }

    private func runVideo(_ conn: Connection, _ sid: String) {
        stateLock.lock()
        let ok = session == sid && control != nil
        let old = video
        if ok { video = conn }
        stateLock.unlock()
        guard ok else {
            conn.send(Wire.bye(reason: 3, text: "会话号对不上"))
            return
        }
        old?.shutdownNow()
        conn.setReceiveTimeout(seconds: 0)  // 画面连接不设接收超时：暂停和重新对齐之间本来就没有数据
        while let m = conn.readMessage() {
            let tRecv = nowUs()
            videoGate.lock()
            stateLock.lock(); let current = video === conn; stateLock.unlock()
            if current {
                switch Msg(rawValue: m.type) {
                case .config?:
                    if let c = Wire.parseConfig(m.payload) { delegate?.serverConfig(c) }
                case .video?:
                    if let f = Wire.parseFrame(m.payload) { delegate?.serverFrame(f, tRecv: tRecv) }
                default:
                    break
                }
            }
            videoGate.unlock()
            if !current { break }  // 已被新的画面连接或新会话取代
        }
        stateLock.lock()
        if video === conn { video = nil }
        stateLock.unlock()
    }
}
