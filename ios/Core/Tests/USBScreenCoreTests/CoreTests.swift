import XCTest
@testable import USBScreenCore

private func hex(_ s: String) -> Data {
    var d = Data()
    var i = s.startIndex
    while i < s.endIndex {
        let j = s.index(i, offsetBy: 2)
        d.append(UInt8(s[i..<j], radix: 16)!)
        i = j
    }
    return d
}

/// 仓库根的 shared/ 下的文件。ios/Core/Tests/USBScreenCoreTests/CoreTests.swift 往上 5 层是仓库根。
private func sharedJSON(_ file: String) -> [[String: Any]] {
    var url = URL(fileURLWithPath: #filePath)
    for _ in 0..<5 { url.deleteLastPathComponent() }
    url.appendPathComponent("shared/" + file)
    return try! JSONSerialization.jsonObject(with: Data(contentsOf: url)) as! [[String: Any]]
}

private func num(_ f: [String: Any], _ key: String) -> NSNumber { return f[key] as! NSNumber }

final class VectorTests: XCTestCase {
    private var list: [[String: Any]] = []
    private var vectors: [String: [String: Any]] = [:]

    override func setUp() {
        list = sharedJSON("protocol-v2-vectors.json")
        for v in list { vectors[v["name"] as! String] = v }
    }

    private func message(_ name: String) -> Data { return hex(vectors[name]!["hex"] as! String) }
    private func payload(_ name: String) -> Data { return message(name).dropFirst(Wire.headerSize) }
    private func field(_ name: String, _ key: String) -> UInt64 {
        return num(vectors[name]!["fields"] as! [String: Any], key).uint64Value
    }

    func testAllVectorsPresent() {
        XCTAssertEqual(list.count, 22)
        XCTAssertEqual(vectors.count, 22)
    }

    func testHeader() {
        let h = Wire.header(message("ack").prefix(Wire.headerSize))!
        XCTAssertEqual(h.type, Msg.ack.rawValue)
        XCTAssertEqual(h.length, 30)
        XCTAssertNil(Wire.header(Data([1, 2])))
        // 长度正好等于上限可以，多 1 就拒绝（与电脑端 MessageReader 一致）
        XCTAssertEqual(Wire.header(hex("0400400000"))?.length, Wire.maxLength)
        XCTAssertNil(Wire.header(hex("0400400001")))
        XCTAssertNil(Wire.header(hex("04ffffffff")))
    }

    func testMessagesTheIpadSendsMatchSharedBytes() {
        let t = field("ping", "t")
        XCTAssertEqual(Wire.ping(seq: 7, t: t), message("ping"))
        XCTAssertEqual(Wire.pong(seq: 7, t: t, tRx: t + 1), message("pong"))
        XCTAssertEqual(Wire.keyframe(reason: 1, code: -12909, epoch: 3), message("keyframe"))
        XCTAssertEqual(Wire.pause(reason: 1), message("pause"))
        XCTAssertEqual(Wire.resume(), message("resume"))
        XCTAssertEqual(Wire.ack(epoch: 3, seq: 258, tRecv: t, tDecoded: t + 2, tPresent: t + 3), message("ack"))
        XCTAssertEqual(Wire.luma(epoch: 3, seq: 258, luma: 200, tRecv: t, tDecoded: t + 2, tPresent: t + 3), message("luma"))
        XCTAssertEqual(Wire.bye(reason: 2, text: "被新会话顶掉"), message("bye"))
    }

    func testMessagesTheIpadReceivesParseToSharedFields() {
        let t = field("cursor", "t")
        // payload() 返回的是起点不为 0 的切片，顺带验证解析不依赖下标从 0 开始
        XCTAssertEqual(Wire.parseCursor(payload("cursor")), CursorMsg(x: 0.25, y: 0.5, visible: true, t: t))
        XCTAssertEqual(Wire.parsePing(payload("ping")), PingMsg(seq: 7, t: t))
        XCTAssertEqual(Wire.parsePong(payload("pong")), PongMsg(seq: 7, t: t, tRx: t + 1))
        XCTAssertEqual(Wire.parseMeasure(payload("measure_luma_on")), MeasureMsg(mode: 1, rect: nil))
        XCTAssertEqual(Wire.parseMeasure(payload("measure_rect")), MeasureMsg(mode: 2, rect: [10, 20, 300, 400]))
        XCTAssertEqual(Wire.parseConfig(payload("config")),
                       ConfigMsg(epoch: 3, width: 1600, height: 1200, fps: 60, matrix: 0, fullRange: 0,
                                 sps: hex("6764002a"), pps: hex("68ee3c80")))
        let f = Wire.parseFrame(payload("frame"))!
        XCTAssertEqual(f.epoch, 3); XCTAssertEqual(f.seq, 258); XCTAssertTrue(f.isIDR)
        XCTAssertEqual(f.tOut, t); XCTAssertEqual(f.damage, Data())
        XCTAssertEqual(f.nals, hex("000000046588840a00000003419a02"))
        let h = Wire.parseHello(payload("hello"))!
        XCTAssertEqual(h["protocol"] as? Int, 2)
        XCTAssertEqual(h["role"] as? String, "control")
        XCTAssertEqual(h["session"] as? String, "9f3a5c0211aa77e0")
    }

    /// shared/protocol-v2-vectors.json 的每一条：消息头对得上；能解的解出来和 fields 一致；
    /// 能编的编出来和 hex 逐字节一致。hello 只比解码后的字段（各语言 JSON 键序、转义不同）。
    func testEverySharedVector() {
        for v in list {
            let name = v["name"] as! String
            let msg = hex(v["hex"] as! String)
            let p = msg.dropFirst(Wire.headerSize)
            let f = v["fields"] as! [String: Any]
            let type = (v["type"] as! NSNumber).uint8Value

            let h = Wire.header(msg.prefix(Wire.headerSize))
            XCTAssertEqual(h?.type, type, name)
            XCTAssertEqual(h?.length, p.count, name)

            switch Msg(rawValue: type) {
            case .cursor?:
                XCTAssertEqual(Wire.parseCursor(p),
                               CursorMsg(x: num(f, "x").floatValue, y: num(f, "y").floatValue,
                                         visible: num(f, "visible").intValue != 0, t: num(f, "t").uint64Value), name)
            case .ping?:
                let m = PingMsg(seq: num(f, "seq").uint32Value, t: num(f, "t").uint64Value)
                XCTAssertEqual(Wire.parsePing(p), m, name)
                XCTAssertEqual(Wire.ping(seq: m.seq, t: m.t), msg, name)
            case .pong?:
                let m = PongMsg(seq: num(f, "seq").uint32Value, t: num(f, "t").uint64Value, tRx: num(f, "t_rx").uint64Value)
                XCTAssertEqual(Wire.parsePong(p), m, name)
                XCTAssertEqual(Wire.pong(seq: m.seq, t: m.t, tRx: m.tRx), msg, name)
            case .keyframe?:
                XCTAssertEqual(Wire.keyframe(reason: num(f, "reason").uint8Value, code: num(f, "code").int32Value,
                                             epoch: num(f, "epoch").uint16Value), msg, name)
            case .pause?:
                XCTAssertEqual(Wire.pause(reason: num(f, "reason").uint8Value), msg, name)
            case .resume?:
                XCTAssertEqual(Wire.resume(), msg, name)
            case .ack?:
                let m = AckMsg(epoch: num(f, "epoch").uint16Value, seq: num(f, "seq").uint32Value,
                               tRecv: num(f, "t_recv").uint64Value, tDecoded: num(f, "t_decoded").uint64Value,
                               tPresent: num(f, "t_present").uint64Value)
                XCTAssertEqual(Wire.parseAck(p), m, name)
                XCTAssertEqual(Wire.ack(epoch: m.epoch, seq: m.seq, tRecv: m.tRecv, tDecoded: m.tDecoded, tPresent: m.tPresent), msg, name)
            case .measure?:
                let rect = (f["rect"] as? [NSNumber])?.map { $0.uint16Value }
                XCTAssertEqual(Wire.parseMeasure(p), MeasureMsg(mode: num(f, "mode").uint8Value, rect: rect), name)
            case .measureResult?:
                XCTAssertEqual(num(f, "mode").intValue, 1, name)
                let m = LumaMsg(epoch: num(f, "epoch").uint16Value, seq: num(f, "seq").uint32Value, luma: num(f, "luma").uint8Value,
                                tRecv: num(f, "t_recv").uint64Value, tDecoded: num(f, "t_decoded").uint64Value,
                                tPresent: num(f, "t_present").uint64Value)
                XCTAssertEqual(Wire.parseLuma(p), m, name)
                XCTAssertEqual(Wire.luma(epoch: m.epoch, seq: m.seq, luma: m.luma, tRecv: m.tRecv, tDecoded: m.tDecoded,
                                         tPresent: m.tPresent), msg, name)
            case .bye?:
                let m = ByeMsg(reason: num(f, "reason").uint8Value, text: f["text"] as! String)
                XCTAssertEqual(Wire.parseBye(p), m, name)
                XCTAssertEqual(Wire.bye(reason: m.reason, text: m.text), msg, name)
            case .config?:
                XCTAssertEqual(Wire.parseConfig(p),
                               ConfigMsg(epoch: num(f, "epoch").uint16Value, width: num(f, "width").uint16Value,
                                         height: num(f, "height").uint16Value, fps: num(f, "fps").uint8Value,
                                         matrix: num(f, "matrix").uint8Value, fullRange: num(f, "full_range").uint8Value,
                                         sps: hex(f["sps"] as! String), pps: hex(f["pps"] as! String)), name)
            case .video?:
                var nals = ByteWriter()
                for n in f["nals"] as! [String] {
                    let b = hex(n)
                    nals.u32(UInt32(b.count)); nals.data.append(b)
                }
                XCTAssertEqual(Wire.parseFrame(p),
                               FrameMsg(epoch: num(f, "epoch").uint16Value, seq: num(f, "seq").uint32Value,
                                        flags: num(f, "flags").uint8Value, tOut: num(f, "t_out").uint64Value,
                                        damage: hex(f["damage"] as! String), nals: nals.data), name)
            case .hello?:
                // 按解码后的字段比，不比字节
                let parsed = Wire.parseHello(p)
                XCTAssertNotNil(parsed, name)
                XCTAssertEqual(parsed.map { NSDictionary(dictionary: $0) }, NSDictionary(dictionary: f), name)
                let again = Wire.parseHello(Wire.hello(f).dropFirst(Wire.headerSize))
                XCTAssertEqual(again.map { NSDictionary(dictionary: $0) }, NSDictionary(dictionary: f), name)
            default:
                XCTFail("样例 \(name) 的类型 \(type) 没有对应的检查")
            }
        }
    }

    /// shared/protocol-v2-malformed.json 的每一条都必须被拒绝（返回 nil），且不崩溃。
    func testEverySharedMalformedInputIsRejected() {
        let entries = sharedJSON("protocol-v2-malformed.json")
        XCTAssertEqual(entries.count, 18)
        for e in entries {
            let name = e["name"] as! String
            let decoder = e["decoder"] as! String
            XCTAssertEqual(e["expect"] as? String, "reject", name)
            let p = hex(e["payload_hex"] as! String)
            let rejected: Bool
            switch decoder {
            case "ack": rejected = Wire.parseAck(p) == nil
            case "cursor": rejected = Wire.parseCursor(p) == nil
            case "hello": rejected = Wire.parseHello(p) == nil
            case "bye": rejected = Wire.parseBye(p) == nil
            case "measure": rejected = Wire.parseMeasure(p) == nil
            case "luma": rejected = Wire.parseLuma(p) == nil
            case "config": rejected = Wire.parseConfig(p) == nil
            case "frame": rejected = Wire.parseFrame(p) == nil
            case "reader": rejected = Wire.header(p.prefix(Wire.headerSize)) == nil  // 整段字节流，只看消息头
            default:
                XCTFail("非法样例 \(name) 的解码器 \(decoder) 没有对应的检查")
                continue
            }
            print("malformed \(name) [\(decoder), \(p.count) bytes]: \(rejected ? "rejected" : "ACCEPTED")")
            XCTAssertTrue(rejected, name)
        }
    }

    func testMalformedPayloadsGiveNil() {
        XCTAssertNil(Wire.parseCursor(Data([0, 0, 0])))
        XCTAssertNil(Wire.parsePing(Data()))
        XCTAssertNil(Wire.parsePong(Data(count: 19)))
        XCTAssertNil(Wire.parseMeasure(Data()))
        XCTAssertNil(Wire.parseConfig(Data(count: 9)))
        XCTAssertNil(Wire.parseConfig(payload("config").dropLast(1)))
        XCTAssertNil(Wire.parseFrame(Data(count: 3)))
        XCTAssertNil(Wire.parseFrame(payload("frame").dropLast(1)))   // 最后一个 NAL 被截断
        XCTAssertNil(Wire.parseHello(Data("[1]".utf8)))
        XCTAssertNil(Wire.parseHello(Data("{oops".utf8)))
    }

    func testHelloAndStatsAreJSONObjects() {
        let m = Wire.hello(["protocol": 2, "role": "video"])
        XCTAssertEqual(m.first, Msg.hello.rawValue)
        XCTAssertEqual(Wire.parseHello(m.dropFirst(Wire.headerSize))?["role"] as? String, "video")
        XCTAssertEqual(Wire.stats(["decode_fps": 60]).first, Msg.stats.rawValue)
    }

    func testEpochOrderingWithWraparound() {
        XCTAssertTrue(Wire.isNewer(4, than: 3))
        XCTAssertFalse(Wire.isNewer(3, than: 3))
        XCTAssertFalse(Wire.isNewer(2, than: 3))
        XCTAssertTrue(Wire.isNewer(1, than: 65535))
        XCTAssertFalse(Wire.isNewer(65535, than: 1))
    }
}

final class ClockSyncTests: XCTestCase {
    /// iPad 端的 offsetUs = 电脑时钟 − iPad 时钟（电脑端的同名量方向相反：iPad − 电脑）。
    /// 这里电脑时钟比 iPad 快 500000 微秒：iPad 在 1000 发出，路上 500，
    /// 电脑在自己的 501500（= iPad 的 1500）收到，iPad 在 2000 收到应答。
    func testOffsetFromFourTimestamps() {
        var c = ClockSync()
        XCTAssertNil(c.offsetUs)
        XCTAssertEqual(c.onPong(tSend: 1000, tRxRemote: 501_500, now: 2000), 1000)
        XCTAssertEqual(c.offsetUs, 500_000)   // 正数 = 电脑时钟走在前面
    }

    /// 反过来，电脑时钟比 iPad 慢时偏移为负。
    func testOffsetIsNegativeWhenPcClockIsBehind() {
        var c = ClockSync()
        c.onPong(tSend: 501_000, tRxRemote: 1500, now: 502_000)
        XCTAssertEqual(c.offsetUs, -500_000)
    }

    func testShortestRoundTripOfLastTenWins() {
        var c = ClockSync()
        c.onPong(tSend: 0, tRxRemote: 100_050, now: 100)
        c.onPong(tSend: 1000, tRxRemote: 109_000, now: 9000)
        XCTAssertEqual(c.offsetUs, 100_000)
        for i in 0..<10 {
            let b = UInt64(10_000 * i)
            c.onPong(tSend: b, tRxRemote: b + 200_150, now: b + 300)
        }
        XCTAssertEqual(c.offsetUs, 200_000)
    }

    func testNegativeRoundTripIgnoredAndReset() {
        var c = ClockSync()
        XCTAssertNil(c.onPong(tSend: 5000, tRxRemote: 1, now: 4000))
        XCTAssertNil(c.offsetUs)
        c.onPong(tSend: 0, tRxRemote: 50, now: 100)
        c.reset()
        XCTAssertNil(c.offsetUs)
    }
}

final class PacingStatsTests: XCTestCase {
    func testTickBucketsAndLongestGap() {
        var s = PacingStats()
        for n in [1, 1, 0, 0, 0, 2, 1, 0, 3] { s.tick(newFrames: n) }
        let d = s.take()
        XCTAssertEqual(d["ticks0"] as? Int, 4)
        XCTAssertEqual(d["ticks1"] as? Int, 3)
        XCTAssertEqual(d["ticks2p"] as? Int, 2)
        XCTAssertEqual(d["gap_max"] as? Int, 3)
    }

    func testGapContinuesAcrossTake() {
        var s = PacingStats()
        s.tick(newFrames: 0); s.tick(newFrames: 0)
        _ = s.take()
        s.tick(newFrames: 0)
        XCTAssertEqual(s.take()["gap_max"] as? Int, 3)
    }

    func testArrivalIntervalsCursorAndInflight() {
        var s = PacingStats()
        for t in [1.000, 1.016, 1.033, 1.083] { s.frameArrived(at: t) }
        s.cursorDelay(ms: 8); s.cursorDelay(ms: 12); s.cursorDelay(ms: 30)
        s.inflight(2); s.inflight(4); s.inflight(1)
        let d = s.take()
        XCTAssertEqual(d["arrive_ms_p50"] as! Double, 17, accuracy: 0.01)
        XCTAssertEqual(d["arrive_ms_max"] as! Double, 50, accuracy: 0.01)
        XCTAssertEqual(d["cursor_ms_p50"] as! Double, 12, accuracy: 0.01)
        XCTAssertEqual(d["cursor_ms_p95"] as! Double, 30, accuracy: 0.01)
        XCTAssertEqual(d["cursor_ms_max"] as! Double, 30, accuracy: 0.01)
        XCTAssertEqual(d["inflight_max"] as? Int, 4)
        let empty = s.take()
        XCTAssertEqual(empty["arrive_ms_p95"] as! Double, 0, accuracy: 0.01)
        XCTAssertEqual(empty["inflight_max"] as? Int, 0)
    }

    func testPercentileNearestRank() {
        let v = (1...100).map(Double.init)
        XCTAssertEqual(PacingStats.percentile(v, 50), 50)
        XCTAssertEqual(PacingStats.percentile(v, 99), 99)
        XCTAssertEqual(PacingStats.percentile([7], 99), 7)
        XCTAssertEqual(PacingStats.percentile([], 50), 0)
    }
}
