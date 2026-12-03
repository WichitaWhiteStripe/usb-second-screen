import Foundation

/// 协议第 2 版的消息类型。每条消息：类型 u8 + 长度 u32 大端 + 内容；多字节整数一律大端。
enum Msg: UInt8 {
    case cursor = 1, ping = 2, pong = 3, video = 4, stats = 5
    case hello = 8, keyframe = 9, pause = 10, resume = 11, ack = 12
    case measure = 13, measureResult = 14, bye = 15, config = 16
}

struct CursorMsg: Equatable { var x: Float; var y: Float; var visible: Bool; var t: UInt64 }
struct PingMsg: Equatable { var seq: UInt32; var t: UInt64 }
struct PongMsg: Equatable { var seq: UInt32; var t: UInt64; var tRx: UInt64 }
struct MeasureMsg: Equatable { var mode: UInt8; var rect: [UInt16]? }
struct ConfigMsg: Equatable {
    var epoch: UInt16; var width: UInt16; var height: UInt16; var fps: UInt8
    var matrix: UInt8; var fullRange: UInt8; var sps: Data; var pps: Data
}
struct FrameMsg: Equatable {
    var epoch: UInt16; var seq: UInt32; var flags: UInt8; var tOut: UInt64
    var damage: Data
    var nals: Data  // 带 4 字节长度前缀的 NAL，原样，可直接交给解码器
    var isIDR: Bool { return flags & 1 != 0 }
}
struct ByeMsg: Equatable { var reason: UInt8; var text: String }
struct AckMsg: Equatable { var epoch: UInt16; var seq: UInt32; var tRecv: UInt64; var tDecoded: UInt64; var tPresent: UInt64 }
struct LumaMsg: Equatable {
    var epoch: UInt16; var seq: UInt32; var luma: UInt8
    var tRecv: UInt64; var tDecoded: UInt64; var tPresent: UInt64
}
/// 回传的一块像素（测量结果，mode 2）。pixels 是 NV12：先 w×h 字节亮度，再 w×h/2 字节色度。
struct ReadbackMsg: Equatable {
    var epoch: UInt16; var seq: UInt32; var format: UInt8
    var x: UInt16; var y: UInt16; var w: UInt16; var h: UInt16
    var pixels: Data
}

/// 按大端顺序读字段；越界时各方法返回 nil。
struct ByteReader {
    private let d: Data
    private var i: Int
    init(_ data: Data) { d = data; i = data.startIndex }
    var remaining: Int { return d.endIndex - i }

    mutating func u8() -> UInt8? {
        guard remaining >= 1 else { return nil }
        defer { i += 1 }
        return d[i]
    }
    private mutating func uint(_ n: Int) -> UInt64? {
        guard remaining >= n else { return nil }
        var v: UInt64 = 0
        for k in 0..<n { v = v << 8 | UInt64(d[i + k]) }
        i += n
        return v
    }
    mutating func u16() -> UInt16? { return uint(2).map { UInt16($0) } }
    mutating func u32() -> UInt32? { return uint(4).map { UInt32($0) } }
    mutating func u64() -> UInt64? { return uint(8) }
    mutating func f32() -> Float? { return u32().map { Float(bitPattern: $0) } }
    mutating func bytes(_ n: Int) -> Data? {
        guard n >= 0, remaining >= n else { return nil }
        defer { i += n }
        return d.subdata(in: i..<(i + n))
    }
    mutating func rest() -> Data { return bytes(remaining) ?? Data() }
}

struct ByteWriter {
    var data = Data()
    mutating func u8(_ v: UInt8) { data.append(v) }
    mutating func u16(_ v: UInt16) { data.append(UInt8(v >> 8)); data.append(UInt8(v & 0xFF)) }
    mutating func u32(_ v: UInt32) { for s in [24, 16, 8, 0] { data.append(UInt8((v >> UInt32(s)) & 0xFF)) } }
    mutating func u64(_ v: UInt64) { for s in [56, 48, 40, 32, 24, 16, 8, 0] { data.append(UInt8((v >> UInt64(s)) & 0xFF)) } }
    mutating func i32(_ v: Int32) { u32(UInt32(bitPattern: v)) }
}

enum Wire {
    static let version = 2
    static let maxLength = 4 * 1024 * 1024  // 单条消息内容的长度上限，超过即断开该连接
    static let headerSize = 5

    /// 5 字节消息头 → (类型, 内容长度)。不足 5 字节或长度超过 maxLength 返回 nil（调用方断开连接）。
    static func header(_ h: Data) -> (type: UInt8, length: Int)? {
        var r = ByteReader(h)
        guard let t = r.u8(), let n = r.u32(), Int(n) <= maxLength else { return nil }
        return (t, Int(n))
    }

    static func message(_ type: Msg, _ payload: Data = Data()) -> Data {
        var w = ByteWriter()
        w.u8(type.rawValue); w.u32(UInt32(payload.count))
        w.data.append(payload)
        return w.data
    }

    // MARK: iPad 发出的消息（返回完整的一条消息）
    static func ping(seq: UInt32, t: UInt64) -> Data {
        var w = ByteWriter(); w.u32(seq); w.u64(t)
        return message(.ping, w.data)
    }
    static func pong(seq: UInt32, t: UInt64, tRx: UInt64) -> Data {
        var w = ByteWriter(); w.u32(seq); w.u64(t); w.u64(tRx)
        return message(.pong, w.data)
    }
    static func keyframe(reason: UInt8, code: Int32, epoch: UInt16) -> Data {
        var w = ByteWriter(); w.u8(reason); w.i32(code); w.u16(epoch)
        return message(.keyframe, w.data)
    }
    static func pause(reason: UInt8) -> Data { return message(.pause, Data([reason])) }
    static func resume() -> Data { return message(.resume) }
    static func ack(epoch: UInt16, seq: UInt32, tRecv: UInt64, tDecoded: UInt64, tPresent: UInt64) -> Data {
        var w = ByteWriter(); w.u16(epoch); w.u32(seq); w.u64(tRecv); w.u64(tDecoded); w.u64(tPresent)
        return message(.ack, w.data)
    }
    static func luma(epoch: UInt16, seq: UInt32, luma: UInt8, tRecv: UInt64, tDecoded: UInt64, tPresent: UInt64) -> Data {
        var w = ByteWriter(); w.u8(1); w.u16(epoch); w.u32(seq); w.u8(luma); w.u64(tRecv); w.u64(tDecoded); w.u64(tPresent)
        return message(.measureResult, w.data)
    }
    static func readback(_ m: ReadbackMsg) -> Data {
        var w = ByteWriter(); w.u8(2); w.u16(m.epoch); w.u32(m.seq); w.u8(m.format)
        w.u16(m.x); w.u16(m.y); w.u16(m.w); w.u16(m.h)
        w.data.append(m.pixels)
        return message(.measureResult, w.data)
    }
    static func bye(reason: UInt8, text: String) -> Data {
        var p = Data([reason]); p.append(Data(text.utf8))
        return message(.bye, p)
    }
    static func stats(_ fields: [String: Any]) -> Data { return message(.stats, json(fields)) }
    static func hello(_ fields: [String: Any]) -> Data { return message(.hello, json(fields)) }

    /// 不能转成 JSON 的内容（如 NaN）给 "{}"。要先用 isValidJSONObject 判断：
    /// data(withJSONObject:) 对不合法的对象抛的是 NSException，try? 接不住，会直接崩。
    private static func json(_ fields: [String: Any]) -> Data {
        guard JSONSerialization.isValidJSONObject(fields),
              let d = try? JSONSerialization.data(withJSONObject: fields) else { return Data("{}".utf8) }
        return d
    }

    // MARK: iPad 收到的消息（参数是消息内容，不含 5 字节头；内容不合法返回 nil）
    // 定长消息的内容比格式长时忽略多出的部分（以后加可选字段），与电脑端一致。
    static func parseHello(_ p: Data) -> [String: Any]? {
        guard helloShapeOK(p) else { return nil }
        return (try? JSONSerialization.jsonObject(with: p)) as? [String: Any]
    }

    static let helloMaxLength = 65536
    static let helloMaxDepth = 16

    /// 握手内容交给 JSONSerialization 之前的预检：长度不超过 helloMaxLength，
    /// 字符串之外 [ 和 { 的嵌套不超过 helloMaxDepth 层，且不含 0x00 字节。
    /// 这样拒绝超深嵌套不依赖系统解析器的行为（老系统上递归解析可能爆栈）。
    /// 0x00：JSONSerialization 会自动识别 UTF-16 / UTF-32，那样的内容每个括号之间夹着 0x00，
    /// 按字节数的深度检查就数不对；电脑端只认 UTF-8，合法的 UTF-8 JSON 里也不会有 0x00。
    static func helloShapeOK(_ p: Data) -> Bool {
        if p.count > helloMaxLength { return false }
        var depth = 0, inString = false, escaped = false
        for b in p {
            if b == 0 { return false }
            if inString {
                if escaped { escaped = false }
                else if b == 0x5C { escaped = true }       // 反斜杠：下一个字节不算引号
                else if b == 0x22 { inString = false }     // "
            } else if b == 0x22 {
                inString = true
            } else if b == 0x5B || b == 0x7B {             // [ {
                depth += 1
                if depth > helloMaxDepth { return false }
            } else if b == 0x5D || b == 0x7D {             // ] }
                depth -= 1
            }
        }
        return true
    }
    static func parseCursor(_ p: Data) -> CursorMsg? {
        var r = ByteReader(p)
        guard let x = r.f32(), let y = r.f32(), let v = r.u8(), let t = r.u64() else { return nil }
        return CursorMsg(x: x, y: y, visible: v != 0, t: t)
    }
    static func parsePing(_ p: Data) -> PingMsg? {
        var r = ByteReader(p)
        guard let seq = r.u32(), let t = r.u64() else { return nil }
        return PingMsg(seq: seq, t: t)
    }
    static func parsePong(_ p: Data) -> PongMsg? {
        var r = ByteReader(p)
        guard let seq = r.u32(), let t = r.u64(), let tRx = r.u64() else { return nil }
        return PongMsg(seq: seq, t: t, tRx: tRx)
    }
    /// 只有 1 字节是不带矩形的指令；带矩形就必须完整（8 字节），截断的拒绝。
    static func parseMeasure(_ p: Data) -> MeasureMsg? {
        var r = ByteReader(p)
        guard let mode = r.u8() else { return nil }
        if r.remaining == 0 { return MeasureMsg(mode: mode, rect: nil) }
        guard let x = r.u16(), let y = r.u16(), let w = r.u16(), let h = r.u16() else { return nil }
        return MeasureMsg(mode: mode, rect: [x, y, w, h])
    }
    static func parseConfig(_ p: Data) -> ConfigMsg? {
        var r = ByteReader(p)
        guard let epoch = r.u16(), let width = r.u16(), let height = r.u16(), let fps = r.u8(),
              let matrix = r.u8(), let full = r.u8(),
              let n = r.u16(), let sps = r.bytes(Int(n)), let m = r.u16(), let pps = r.bytes(Int(m)) else { return nil }
        return ConfigMsg(epoch: epoch, width: width, height: height, fps: fps, matrix: matrix, fullRange: full, sps: sps, pps: pps)
    }
    static func parseFrame(_ p: Data) -> FrameMsg? {
        var r = ByteReader(p)
        guard let epoch = r.u16(), let seq = r.u32(), let flags = r.u8(), let tOut = r.u64(),
              let dlen = r.u16(), let damage = r.bytes(Int(dlen)) else { return nil }
        let nals = r.rest()
        var check = ByteReader(nals)  // 长度前缀必须正好把剩下的字节用完
        while check.remaining > 0 {
            guard let n = check.u32(), check.bytes(Int(n)) != nil else { return nil }
        }
        return FrameMsg(epoch: epoch, seq: seq, flags: flags, tOut: tOut, damage: damage, nals: nals)
    }
    /// 去掉长度为 0 的 NAL。参数是 parseFrame 验过的 nals（带 4 字节长度前缀）；
    /// 一个非空 NAL 都没有时返回空 Data，调用方跳过这帧、不交给解码器。格式不对也返回空。
    static func dropEmptyNALs(_ nals: Data) -> Data {
        var out = Data(), r = ByteReader(nals), sawEmpty = false
        while r.remaining > 0 {
            guard let n = r.u32(), let body = r.bytes(Int(n)) else { return Data() }
            if n == 0 { sawEmpty = true; continue }
            var w = ByteWriter(); w.u32(n)
            out.append(w.data); out.append(body)
        }
        return sawEmpty ? out : nals
    }

    /// 再见：原因 u8 + UTF-8 文本（非法字节替换成 U+FFFD）。
    static func parseBye(_ p: Data) -> ByeMsg? {
        var r = ByteReader(p)
        guard let reason = r.u8() else { return nil }
        return ByeMsg(reason: reason, text: String(decoding: r.rest(), as: UTF8.self))
    }

    // MARK: iPad 自己发出的消息的解码（App 用不到，只为和 shared/ 的样例两头对照）
    static func parseAck(_ p: Data) -> AckMsg? {
        var r = ByteReader(p)
        guard let epoch = r.u16(), let seq = r.u32(), let a = r.u64(), let b = r.u64(), let c = r.u64() else { return nil }
        return AckMsg(epoch: epoch, seq: seq, tRecv: a, tDecoded: b, tPresent: c)
    }
    /// 不是亮度探测（mode != 1）也返回 nil。
    static func parseLuma(_ p: Data) -> LumaMsg? {
        var r = ByteReader(p)
        guard let mode = r.u8(), mode == 1, let epoch = r.u16(), let seq = r.u32(), let luma = r.u8(),
              let a = r.u64(), let b = r.u64(), let c = r.u64() else { return nil }
        return LumaMsg(epoch: epoch, seq: seq, luma: luma, tRecv: a, tDecoded: b, tPresent: c)
    }

    /// 不是回传（mode != 2）、块头被截断、像素格式不认识、起点不是偶数、宽高不是正偶数、
    /// 超过 Readback.maxPixels、像素字节数不是 w×h×3/2：都返回 nil。规则与电脑端 unpack_readback 相同。
    static func parseReadback(_ p: Data) -> ReadbackMsg? {
        var r = ByteReader(p)
        guard let mode = r.u8(), mode == 2, let epoch = r.u16(), let seq = r.u32(), let format = r.u8(),
              let x = r.u16(), let y = r.u16(), let w = r.u16(), let h = r.u16() else { return nil }
        let pixels = r.rest()
        let n = Int(w) * Int(h)
        guard format == Readback.formatVideoRange || format == Readback.formatFullRange,
              x % 2 == 0, y % 2 == 0,
              w > 0, h > 0, w % 2 == 0, h % 2 == 0, n <= Readback.maxPixels, pixels.count == n * 3 / 2 else { return nil }
        return ReadbackMsg(epoch: epoch, seq: seq, format: format, x: x, y: y, w: w, h: h, pixels: pixels)
    }

    /// 世代号是否比当前的新（u16 回绕按序号比较）。
    static func isNewer(_ epoch: UInt16, than current: UInt16) -> Bool {
        let d = epoch &- current
        return d != 0 && d < 0x8000
    }
}
