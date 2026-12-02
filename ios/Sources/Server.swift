import Foundation

enum MsgType: UInt8 { case cursor = 1, ping = 2, video = 4, stats = 5 }

protocol ServerDelegate: AnyObject {
    func serverStateChanged(_ text: String)
    func serverCursor(x: Float, y: Float, visible: Bool)
    func serverVideo(_ data: Data)
}

final class Server {
    static let port: UInt16 = 27100
    weak var delegate: ServerDelegate?
    private var clientFD: Int32 = -1
    private let writeLock = NSLock()

    func start() { Thread.detachNewThread { [weak self] in self?.acceptLoop() } }

    func send(type: MsgType, payload: Data) {
        writeLock.lock(); defer { writeLock.unlock() }
        guard clientFD >= 0 else { return }
        var len = UInt32(payload.count).bigEndian
        var packet = Data([type.rawValue]); packet.append(Data(bytes: &len, count: 4)); packet.append(payload)
        packet.withUnsafeBytes { raw in
            var off = 0
            while off < packet.count {
                let n = Darwin.send(clientFD, raw.baseAddress! + off, packet.count - off, 0)
                if n <= 0 { return }
                off += n
            }
        }
    }

    private func acceptLoop() {
        let listenFD = socket(AF_INET, SOCK_STREAM, 0)
        var yes: Int32 = 1
        setsockopt(listenFD, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = Server.port.bigEndian
        addr.sin_addr.s_addr = INADDR_ANY
        let bound = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(listenFD, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
        guard bound == 0, listen(listenFD, 1) == 0 else {
            delegate?.serverStateChanged("监听端口 \(Server.port) 失败 errno=\(errno)"); return
        }
        delegate?.serverStateChanged("等待电脑连接")
        while true {
            let fd = accept(listenFD, nil, nil)
            if fd < 0 { continue }
            setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, socklen_t(MemoryLayout<Int32>.size))
            setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout<Int32>.size))
            writeLock.lock(); clientFD = fd; writeLock.unlock()
            delegate?.serverStateChanged("")
            readLoop(fd)
            writeLock.lock(); close(fd); clientFD = -1; writeLock.unlock()
            delegate?.serverStateChanged("连接断开，等待电脑重连")
        }
    }

    private func readExactly(_ fd: Int32, _ count: Int) -> Data? {
        var data = Data(count: count)
        var off = 0
        let ok = data.withUnsafeMutableBytes { (raw: UnsafeMutableRawBufferPointer) -> Bool in
            while off < count {
                let n = recv(fd, raw.baseAddress! + off, count - off, 0)
                if n <= 0 { return false }
                off += n
            }
            return true
        }
        return ok ? data : nil
    }

    private func readLoop(_ fd: Int32) {
        while true {
            guard let h = readExactly(fd, 5) else { return }
            let len = Int(UInt32(h[1]) << 24 | UInt32(h[2]) << 16 | UInt32(h[3]) << 8 | UInt32(h[4]))
            guard len <= 16 * 1024 * 1024, let p = len > 0 ? readExactly(fd, len) : Data() else { return }
            switch MsgType(rawValue: h[0]) {
            case .cursor? where p.count >= 9:
                func f(_ i: Int) -> Float { Float(bitPattern: p.dropFirst(i).prefix(4).reduce(0) { $0 << 8 | UInt32($1) }) }
                delegate?.serverCursor(x: f(0), y: f(4), visible: p[p.startIndex + 8] != 0)
            case .ping?: send(type: .ping, payload: p)
            case .video?: delegate?.serverVideo(p)
            default: break
            }
        }
    }
}
