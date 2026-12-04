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
        XCTAssertEqual(list.count, 25)
        XCTAssertEqual(vectors.count, 25)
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
            case .measureResult? where num(f, "mode").intValue == 2:
                let m = ReadbackMsg(epoch: num(f, "epoch").uint16Value, seq: num(f, "seq").uint32Value,
                                    format: num(f, "format").uint8Value, x: num(f, "x").uint16Value, y: num(f, "y").uint16Value,
                                    w: num(f, "w").uint16Value, h: num(f, "h").uint16Value, pixels: hex(f["pixels"] as! String))
                XCTAssertEqual(Wire.parseReadback(p), m, name)
                XCTAssertEqual(Wire.readback(m), msg, name)
                XCTAssertNil(Wire.parseLuma(p), name)
            case .measureResult?:
                XCTAssertEqual(num(f, "mode").intValue, 1, name)
                XCTAssertNil(Wire.parseReadback(p), name)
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
        XCTAssertEqual(entries.count, 32)
        for e in entries {
            let name = e["name"] as! String
            let decoder = e["decoder"] as! String
            XCTAssertEqual(e["expect"] as? String, "reject", name)
            let p = hex(e["payload_hex"] as! String)
            let rejected: Bool
            switch decoder {
            case "ack": rejected = Wire.parseAck(p) == nil
            case "cursor": rejected = Wire.parseCursor(p) == nil
            case "hello":
                rejected = Wire.parseHello(p) == nil
                if name == "hello_deep_nesting" {
                    // 必须是预检里的深度检查拒的，不靠系统 JSON 解析器
                    XCTAssertLessThanOrEqual(p.count, Wire.helloMaxLength, name)
                    XCTAssertFalse(Wire.helloShapeOK(p), name)
                }
            case "bye": rejected = Wire.parseBye(p) == nil
            case "measure": rejected = Wire.parseMeasure(p) == nil
            case "luma": rejected = Wire.parseLuma(p) == nil
            case "readback": rejected = Wire.parseReadback(p) == nil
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

    /// NaN、无穷大不能写成 JSON；不崩，发出去的是 {}。
    func testStatsAndHelloWithUnencodableValuesFallBackToEmptyObject() {
        XCTAssertEqual(Wire.stats(["x": Double.nan]), Wire.message(.stats, Data("{}".utf8)))
        XCTAssertEqual(Wire.hello(["x": Double.infinity]), Wire.message(.hello, Data("{}".utf8)))
    }

    func testHelloPrecheckLimitsDepthAndLength() {
        let q = "\""       // 一个引号
        let bs = "\\"      // 一个反斜杠
        func arrays(_ n: Int) -> String { return String(repeating: "[", count: n) + String(repeating: "]", count: n) }

        // 对象里套 15 层数组 = 16 层，通过；再多一层 = 17 层，被预检拒
        let d16 = Data(("{" + q + "a" + q + ":" + arrays(15) + "}").utf8)
        let d17 = Data(("{" + q + "a" + q + ":" + arrays(16) + "}").utf8)
        XCTAssertTrue(Wire.helloShapeOK(d16))
        XCTAssertNotNil(Wire.parseHello(d16))
        XCTAssertFalse(Wire.helloShapeOK(d17))
        XCTAssertNil(Wire.parseHello(d17))

        // 字符串里的括号不算嵌套；转义的引号不会让扫描提前跑出字符串
        let brackets = String(repeating: "[", count: 40)
        // {"a":"[[[…","b":"x\"[[[…"}
        let inString = Data(("{" + q + "a" + q + ":" + q + brackets + q + ","
                             + q + "b" + q + ":" + q + "x" + bs + q + brackets + q + "}").utf8)
        XCTAssertTrue(Wire.helloShapeOK(inString))
        let h = Wire.parseHello(inString)
        XCTAssertEqual(h?["a"] as? String, brackets)
        XCTAssertEqual(h?["b"] as? String, "x" + q + brackets)

        // 字符串以转义的反斜杠结尾（"\\"）时字符串到此结束，后面的括号照常计数
        // {"c":"\\","d":[×16 ]×16} → 17 层，拒
        let after = Data(("{" + q + "c" + q + ":" + q + bs + bs + q + "," + q + "d" + q + ":" + arrays(16) + "}").utf8)
        XCTAssertFalse(Wire.helloShapeOK(after))
        // 同样的开头配 15 层数组 → 16 层，通过，且反斜杠解对
        let afterOK = Data(("{" + q + "c" + q + ":" + q + bs + bs + q + "," + q + "d" + q + ":" + arrays(15) + "}").utf8)
        XCTAssertEqual(Wire.parseHello(afterOK)?["c"] as? String, bs)

        // 长度：正好 65536 字节通过，多 1 字节拒绝
        func padded(_ total: Int) -> Data {   // {"a":"xxx…"}，外壳 8 字节
            return Data(("{" + q + "a" + q + ":" + q + String(repeating: "x", count: total - 8) + q + "}").utf8)
        }
        XCTAssertEqual(padded(Wire.helloMaxLength).count, Wire.helloMaxLength)
        XCTAssertNotNil(Wire.parseHello(padded(Wire.helloMaxLength)))
        XCTAssertFalse(Wire.helloShapeOK(padded(Wire.helloMaxLength + 1)))
        XCTAssertNil(Wire.parseHello(padded(Wire.helloMaxLength + 1)))

        // 样例里的合法 hello 都过预检
        for name in ["hello", "hello_ipad", "hello_video"] { XCTAssertTrue(Wire.helloShapeOK(payload(name)), name) }
    }

    /// 握手只认 UTF-8：含 0x00 的内容一律拒。UTF-16 / UTF-32 编码的合法 hello 也拒
    /// （JSONSerialization 自己会识别这些编码，不拒的话按字节数的深度预检就被绕过了）。
    func testHelloRejectsNulBytesAndNonUTF8Encodings() {
        let text = String(decoding: payload("hello"), as: UTF8.self)
        XCTAssertNotNil(Wire.parseHello(Data(text.utf8)))
        let encodings: [String.Encoding] = [.utf16, .utf16LittleEndian, .utf16BigEndian,
                                            .utf32, .utf32LittleEndian, .utf32BigEndian]
        for enc in encodings {
            let d = text.data(using: enc)!
            XCTAssertTrue(d.contains(0), "\(enc)")
            XCTAssertFalse(Wire.helloShapeOK(d), "\(enc)")
            XCTAssertNil(Wire.parseHello(d), "\(enc)")
        }
        // UTF-16 写的 17 层嵌套：每个括号后面夹一个 0x00，同样被拒
        let deep = String(repeating: "[", count: 17) + String(repeating: "]", count: 17)
        XCTAssertFalse(Wire.helloShapeOK(deep.data(using: .utf16LittleEndian)!))
        // UTF-8 内容里夹一个 0x00（字符串里外都算）
        XCTAssertFalse(Wire.helloShapeOK(Data([0x7B, 0x22, 0x61, 0x00, 0x22, 0x3A, 0x31, 0x7D])))  // {"a\0":1}
        XCTAssertFalse(Wire.helloShapeOK(Data([0x7B, 0x7D, 0x00])))                                // {}\0
        XCTAssertNil(Wire.parseHello(Data([0x7B, 0x7D, 0x00])))
    }

    /// parseFrame 接受 0 个 NAL 和长度为 0 的 NAL；交给解码器之前用 dropEmptyNALs 去掉空的。
    func testDropEmptyNALs() {
        XCTAssertEqual(Wire.dropEmptyNALs(Data()), Data())
        XCTAssertEqual(Wire.dropEmptyNALs(Data([0, 0, 0, 0])), Data())                    // 只有一个空 NAL
        XCTAssertEqual(Wire.dropEmptyNALs(Data([0, 0, 0, 0, 0, 0, 0, 0])), Data())        // 两个空 NAL
        let one = Data([0, 0, 0, 2, 0x65, 0x88])
        XCTAssertEqual(Wire.dropEmptyNALs(one), one)                                      // 没有空的：原样
        let two: [UInt8] = [0, 0, 0, 1, 0x41]
        var mixed = Data([0, 0, 0, 0])          // 空、one、空、two、空
        mixed.append(one); mixed.append(Data([0, 0, 0, 0])); mixed.append(Data(two)); mixed.append(Data([0, 0, 0, 0]))
        var kept = one
        kept.append(Data(two))
        XCTAssertEqual(Wire.dropEmptyNALs(mixed), kept)
        XCTAssertEqual(Wire.dropEmptyNALs(Data([0, 0, 0, 5, 1])), Data())                 // 长度对不上：空
        // 切片（startIndex 不是 0）也对
        var prefixed = Data([9, 9])
        prefixed.append(mixed)
        XCTAssertEqual(Wire.dropEmptyNALs(prefixed.dropFirst(2)), kept)
        // 整条消息只有帧头、没有 NAL 的帧 parseFrame 接受，去空后为空
        var w = ByteWriter(); w.u16(1); w.u32(0); w.u8(0); w.u64(0); w.u16(0)
        let empty = Wire.parseFrame(w.data)
        XCTAssertNotNil(empty)
        XCTAssertTrue(Wire.dropEmptyNALs(empty!.nals).isEmpty)
        // 帧头后面跟一个长度为 0 的 NAL：同样接受，去空后为空
        w.u32(0)
        let zero = Wire.parseFrame(w.data)
        XCTAssertNotNil(zero)
        XCTAssertTrue(Wire.dropEmptyNALs(zero!.nals).isEmpty)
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

    /// 线上来的时刻 ≥ 2^63 时不能崩，也不计样本。
    func testTimestampsBeyondInt64AreIgnored() {
        var c = ClockSync()
        XCTAssertNil(c.onPong(tSend: 1000, tRxRemote: UInt64.max, now: 2000))
        XCTAssertNil(c.onPong(tSend: 1000, tRxRemote: 1 << 63, now: 2000))
        XCTAssertNil(c.onPong(tSend: UInt64.max, tRxRemote: 1500, now: 2000))
        XCTAssertNil(c.onPong(tSend: 1000, tRxRemote: 1500, now: UInt64.max))
        XCTAssertNil(c.offsetUs)
        // 2^63 − 1 还在范围内，照常计入
        XCTAssertEqual(c.onPong(tSend: 1000, tRxRemote: UInt64(Int64.max), now: 2000), 1000)
        XCTAssertEqual(c.offsetUs, Int64.max - 1500)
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

final class FramePacerTests: XCTestCase {
    func testEmptyQueueGivesNil() {
        var p = FramePacer<Int>()
        XCTAssertNil(p.pop().frame)
        XCTAssertEqual(p.depth, 0)
    }

    func testOneFramePerTickOldestFirst() {
        var p = FramePacer<Int>()
        XCTAssertNil(p.push(1)); XCTAssertNil(p.push(2))
        XCTAssertEqual(p.depth, 2)
        XCTAssertEqual(p.pop().frame, 1)   // 一个周期只出一帧，另一帧留到下个周期
        XCTAssertEqual(p.depth, 1)
        XCTAssertEqual(p.pop().frame, 2)
        XCTAssertNil(p.pop().frame)
    }

    func testOverDepthDropsOldest() {
        var p = FramePacer<Int>(capacity: 2)
        XCTAssertNil(p.push(1)); XCTAssertNil(p.push(2))
        XCTAssertEqual(p.push(3), 1)
        XCTAssertEqual(p.push(4), 2)
        XCTAssertEqual(p.depth, 2)
        XCTAssertEqual(p.pop().frame, 3)
        XCTAssertEqual(p.pop().frame, 4)
        let s = p.takeStats()
        XCTAssertEqual(s.queueMax, 2)
        XCTAssertEqual(s.lateDrop, 2)
    }

    func testClearReturnsPendingAndIsNotALateDrop() {
        var p = FramePacer<Int>()
        _ = p.push(1); _ = p.push(2)
        XCTAssertEqual(p.clear(), [1, 2])
        XCTAssertEqual(p.depth, 0)
        XCTAssertNil(p.pop().frame)
        XCTAssertEqual(p.takeStats().lateDrop, 0)
    }

    func testStatsResetEachSecondAndCarryStandingDepth() {
        var p = FramePacer<Int>()
        _ = p.push(1); _ = p.push(2); _ = p.push(3)
        _ = p.pop()
        var s = p.takeStats()
        XCTAssertEqual(s.queueMax, 2); XCTAssertEqual(s.lateDrop, 1)
        s = p.takeStats()            // 还排着一帧：下一秒的最大深度从 1 起
        XCTAssertEqual(s.queueMax, 1); XCTAssertEqual(s.lateDrop, 0)
        _ = p.pop()
        _ = p.takeStats()
        s = p.takeStats()
        XCTAssertEqual(s.queueMax, 0)
    }

    func testCapacityIsAtLeastOne() {
        var p = FramePacer<Int>(capacity: 0)
        XCTAssertNil(p.push(1))
        XCTAssertEqual(p.push(2), 1)
        XCTAssertEqual(p.pop().frame, 2)
    }

    /// 稳态：每个周期来一帧、队列里一直垫着一帧（取帧前深度 2）。
    func testStandingDepthTwoIsTrimmedToOneAfterThirtyTicks() {
        var p = FramePacer<Int>()
        _ = p.push(0); _ = p.push(1)
        var next = 2
        for tick in 1...29 {
            let r = p.pop()
            XCTAssertEqual(r.frame, tick - 1)
            XCTAssertNil(r.trimmed, "tick \(tick)")
            XCTAssertNil(p.push(next)); next += 1
        }
        XCTAssertEqual(p.depth, 2)
        let r = p.pop()                  // 第 30 个周期：裁掉最旧的，显示它后面那帧
        XCTAssertEqual(r.trimmed, 29)
        XCTAssertEqual(r.frame, 30)
        XCTAssertEqual(p.depth, 0)
        XCTAssertEqual(p.takeStats().lateDrop, 1)
        // 之后稳态深度是 1：每个周期照样出一帧，不再裁
        for _ in 1...90 {
            XCTAssertNil(p.push(next))
            XCTAssertEqual(p.depth, 1)
            let q = p.pop()
            XCTAssertEqual(q.frame, next); XCTAssertNil(q.trimmed)
            next += 1
        }
        let s = p.takeStats()
        XCTAssertEqual(s.lateDrop, 0); XCTAssertEqual(s.queueMax, 1); XCTAssertEqual(s.queueAvg, 1)
    }

    /// 偶尔两帧一起到（下个周期又空一拍补回来）：深度到过 2，但不连续，不裁。
    func testOccasionalBurstIsNotTrimmed() {
        var p = FramePacer<Int>()
        var next = 0, shown: [Int] = []
        for tick in 0..<300 {
            let burst = tick % 10 == 0                 // 这个周期到两帧
            let empty = tick % 10 == 5                 // 这个周期一帧没到
            for _ in 0..<(burst ? 2 : (empty ? 0 : 1)) { XCTAssertNil(p.push(next)); next += 1 }
            let r = p.pop()
            XCTAssertNil(r.trimmed, "tick \(tick)")
            if let f = r.frame { shown.append(f) }
        }
        XCTAssertEqual(shown, Array(0..<300))          // 每帧都显示了，顺序不变
        XCTAssertEqual(p.takeStats().lateDrop, 0)
    }

    func testDeepStreakRestartsAfterAShallowTickAndAfterClear() {
        var p = FramePacer<Int>(capacity: 2, trimAfter: 3)
        _ = p.push(0); _ = p.push(1)
        XCTAssertNil(p.pop().trimmed); _ = p.push(2)   // 深 2
        XCTAssertNil(p.pop().trimmed)                  // 深 2，没补帧
        XCTAssertNil(p.pop().trimmed)                  // 深 1：重新数
        _ = p.push(3); _ = p.push(4)
        XCTAssertNil(p.pop().trimmed); _ = p.push(5)
        XCTAssertNil(p.pop().trimmed); _ = p.push(6)
        _ = p.clear()                                  // 清空也重新数
        _ = p.push(7); _ = p.push(8)
        XCTAssertNil(p.pop().trimmed); _ = p.push(9)
        XCTAssertNil(p.pop().trimmed); _ = p.push(10)
        let r = p.pop()                                // 连续第 3 个深 2 的周期
        XCTAssertEqual(r.trimmed, 9); XCTAssertEqual(r.frame, 10)
    }

    func testQueueAvgIsMeanDepthBeforePop() {
        var p = FramePacer<Int>()
        XCTAssertEqual(p.takeStats().queueAvg, 0)      // 没取过帧
        _ = p.pop()                                    // 0
        _ = p.push(1); _ = p.pop()                     // 1
        _ = p.push(2); _ = p.push(3); _ = p.pop()      // 2
        _ = p.pop()                                    // 1
        XCTAssertEqual(p.takeStats().queueAvg, 1)
        _ = p.push(4); _ = p.push(5); _ = p.pop()
        XCTAssertEqual(p.takeStats().queueAvg, 2)      // 每秒清零重算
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

    func testGapMaxDoesNotCarryIntoNextSecond() {
        // 空档在 take 之前就结束了：下一秒不沿用旧值
        var s = PacingStats()
        s.tick(newFrames: 0); s.tick(newFrames: 0); s.tick(newFrames: 1)
        XCTAssertEqual(s.take()["gap_max"] as? Int, 2)
        s.tick(newFrames: 1)
        XCTAssertEqual(s.take()["gap_max"] as? Int, 0)

        // 空档延续到 take，但下一秒第一个周期就有新帧：下一秒也是 0
        var u = PacingStats()
        u.tick(newFrames: 0); u.tick(newFrames: 0)
        XCTAssertEqual(u.take()["gap_max"] as? Int, 2)
        u.tick(newFrames: 1)
        XCTAssertEqual(u.take()["gap_max"] as? Int, 0)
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
        // 这一秒没有样本：不输出 arrive_ms_* / cursor_ms_*，其余键照常
        let empty = s.take()
        XCTAssertEqual(Set(empty.keys), ["ticks0", "ticks1", "ticks2p", "gap_max", "inflight_max", "ticks_step2"])
        XCTAssertEqual(empty["inflight_max"] as? Int, 0)
        // 两类样本各管各的：只有光标样本时只多出 cursor_ms_*
        s.cursorDelay(ms: 5)
        let cursorOnly = s.take()
        XCTAssertEqual(Set(cursorOnly.keys),
                       ["ticks0", "ticks1", "ticks2p", "gap_max", "inflight_max", "ticks_step2",
                        "cursor_ms_p50", "cursor_ms_p95", "cursor_ms_max"])
        XCTAssertEqual(cursorOnly["cursor_ms_max"] as? Double, 5)
        // 只有到达间隔时只多出 arrive_ms_*（上一帧到达时刻跨秒延续，所以一帧就有一个间隔）
        s.frameArrived(at: 1.183)
        let arriveOnly = s.take()
        XCTAssertEqual(Set(arriveOnly.keys),
                       ["ticks0", "ticks1", "ticks2p", "gap_max", "inflight_max", "ticks_step2",
                        "arrive_ms_p50", "arrive_ms_p95", "arrive_ms_max"])
        XCTAssertEqual(arriveOnly["arrive_ms_max"] as! Double, 100, accuracy: 0.01)
    }

    func testStep2CountsFramesExactlyTwoTicksApart() {
        // 30 帧的理想节奏：有、无、有、无……第一帧之前没有参照，不算
        var s = PacingStats()
        for n in [1, 0, 1, 0, 1, 0, 1] { s.tick(newFrames: n) }
        XCTAssertEqual(s.take()["ticks_step2"] as? Int, 3)
        // 间隔跨秒延续：上一秒最后一个周期没有帧，这一秒第一个周期有帧，仍然是「隔 2 个周期」
        s.tick(newFrames: 0); _ = s.take()
        s.tick(newFrames: 1)
        XCTAssertEqual(s.take()["ticks_step2"] as? Int, 1)
        // 60 帧的节奏（每个周期一帧）、隔 3 个周期、一个周期两帧：都不算
        var u = PacingStats()
        for n in [1, 1, 1, 0, 0, 1, 0, 2, 0, 1] { u.tick(newFrames: n) }
        let d = u.take()
        XCTAssertEqual(d["ticks_step2"] as? Int, 1)   // 只有最后那个 1（它前面隔了一个空周期）
        XCTAssertEqual(d["ticks1"] as? Int, 5)
        XCTAssertEqual(s.take()["ticks_step2"] as? Int, 0)
        // 以空周期开头：第一帧之前没有参照帧，「空、有」不算隔 2 个周期；之后照常
        var v = PacingStats()
        for n in [0, 1] { v.tick(newFrames: n) }
        XCTAssertEqual(v.take()["ticks_step2"] as? Int, 0)
        for n in [0, 1, 0, 1] { v.tick(newFrames: n) }
        XCTAssertEqual(v.take()["ticks_step2"] as? Int, 2)
        // 第一帧之前空了好几个周期：一样没有参照，只有后面那一对算
        var w = PacingStats()
        for n in [0, 0, 0, 1, 0, 1] { w.tick(newFrames: n) }
        XCTAssertEqual(w.take()["ticks_step2"] as? Int, 1)
    }

    func testTickTimeAndPresentLeadAreReportedOnlyWhenSampled() {
        var s = PacingStats()
        s.tickTook(ms: 1.234); s.tickTook(ms: 9.876); s.tickTook(ms: 0.5)
        s.presented(leadMs: 16); s.presented(leadMs: 17)
        let d = s.take()
        XCTAssertEqual(d["tick_ms_max"] as! Double, 9.88, accuracy: 0.001)
        XCTAssertEqual(d["present_lead_ms"] as! Double, 16.5, accuracy: 0.001)
        // 取走就清零；下一秒没记过就没有这两个键
        let empty = s.take()
        XCTAssertNil(empty["tick_ms_max"])
        XCTAssertNil(empty["present_lead_ms"])
        // 只记了其中一项时只多出那一项
        s.tickTook(ms: 0)
        XCTAssertEqual(Set(s.take().keys), ["ticks0", "ticks1", "ticks2p", "gap_max", "inflight_max", "ticks_step2", "tick_ms_max"])
    }

    func testPercentileNearestRank() {
        let v = (1...100).map(Double.init)
        XCTAssertEqual(PacingStats.percentile(v, 50), 50)
        XCTAssertEqual(PacingStats.percentile(v, 99), 99)
        XCTAssertEqual(PacingStats.percentile([7], 99), 7)
        XCTAssertEqual(PacingStats.percentile([], 50), 0)
    }
}

final class DisplayOptionsTests: XCTestCase {
    func testStandardIsThePacedLayerWithTwoFrameQueue() {
        XCTAssertEqual(DisplayOptions.standard, DisplayOptions(kind: .layer, queue: 2))
        XCTAssertEqual(DisplayOptions(hello: [:]), DisplayOptions.standard)   // 旧的电脑端不带这两个字段
        XCTAssertEqual(DisplayOptions.standard.label, "layer/2")
        XCTAssertTrue(DisplayOptions.standard.paced)
    }

    func testEveryKindParsesFromItsNameAndLabelsItself() {
        XCTAssertEqual(DisplayKind.allCases.map { $0.rawValue }, ["immediate", "layer", "timed", "contents", "metal"])
        for kind in DisplayKind.allCases {
            let o = DisplayOptions(hello: ["display": kind.rawValue, "queue": 1])
            XCTAssertEqual(o, DisplayOptions(kind: kind, queue: 1))
            XCTAssertEqual(o.paced, kind != .immediate)
            XCTAssertEqual(o.label, kind == .immediate ? "immediate" : "\(kind.rawValue)/1")
        }
    }

    func testEachFieldFallsBackOnItsOwn() {
        // 一个字段不认识不连累另一个
        XCTAssertEqual(DisplayOptions(hello: ["display": "opengl", "queue": 1]), DisplayOptions(kind: .layer, queue: 1))
        XCTAssertEqual(DisplayOptions(hello: ["display": "metal", "queue": 3]), DisplayOptions(kind: .metal, queue: 2))
        XCTAssertEqual(DisplayOptions(hello: ["display": "metal", "queue": 0]), DisplayOptions(kind: .metal, queue: 2))
        XCTAssertEqual(DisplayOptions(hello: ["display": 7, "queue": "1"]), DisplayOptions.standard)
        XCTAssertEqual(DisplayOptions(hello: ["display": "timed", "queue": 1.5]), DisplayOptions(kind: .timed, queue: 2))
        XCTAssertEqual(DisplayOptions(hello: ["display": NSNull()]), DisplayOptions.standard)
    }

    func testQueueIsClampedWhenBuiltDirectly() {
        XCTAssertEqual(DisplayOptions(kind: .layer, queue: 0).queue, 1)
        XCTAssertEqual(DisplayOptions(kind: .layer, queue: 9).queue, 2)
    }

    /// 电脑端发来的握手样例（shared/ 里的 hello_display）解出来就是「自己画、只留最新」。
    func testSharedHelloVectorCarriesDisplayOptions() {
        let v = sharedJSON("protocol-v2-vectors.json").first { $0["name"] as? String == "hello_display" }!
        let payload = hex(v["hex"] as! String).dropFirst(Wire.headerSize)
        let peer = Wire.parseHello(Data(payload))!
        XCTAssertEqual(DisplayOptions(hello: peer), DisplayOptions(kind: .metal, queue: 1))
        XCTAssertEqual(peer["role"] as? String, "control")
    }
}

final class VsyncTests: XCTestCase {
    func testNextRefreshAtOrAfterAMoment() {
        let p = 1.0 / 60
        XCTAssertEqual(Vsync.next(after: 9.9, lastTarget: 10, period: p), 10)            // 还没到上次给的目标时刻：就是它
        XCTAssertEqual(Vsync.next(after: 10, lastTarget: 10, period: p), 10)
        XCTAssertEqual(Vsync.next(after: 10.001, lastTarget: 10, period: p), 10 + p, accuracy: 1e-9)
        XCTAssertEqual(Vsync.next(after: 10 + p, lastTarget: 10, period: p), 10 + p, accuracy: 1e-9)
        XCTAssertEqual(Vsync.next(after: 10 + 2.5 * p, lastTarget: 10, period: p), 10 + 3 * p, accuracy: 1e-9)
    }

    func testBadInputsReturnTheMomentItself() {
        XCTAssertEqual(Vsync.next(after: 5, lastTarget: 1, period: 0), 5)
        XCTAssertEqual(Vsync.next(after: 5, lastTarget: 1, period: -1), 5)
        XCTAssertEqual(Vsync.next(after: 5, lastTarget: .nan, period: 1), 5)
        XCTAssertEqual(Vsync.next(after: 5, lastTarget: 1, period: .infinity), 5)
    }
}

final class YCbCrTests: XCTestCase {
    private func check(_ c: (r: Double, g: Double, b: Double), _ r: Double, _ g: Double, _ b: Double,
                       file: StaticString = #filePath, line: UInt = #line) {
        // 码值取整带来的误差不到 0.005（半个码值约 0.002，三个分量叠加）
        XCTAssertEqual(c.r, r, accuracy: 0.006, file: file, line: line)
        XCTAssertEqual(c.g, g, accuracy: 0.006, file: file, line: line)
        XCTAssertEqual(c.b, b, accuracy: 0.006, file: file, line: line)
    }

    func testLimitedRangeBlackWhiteAndGrey() {
        for bt709 in [true, false] {
            check(YCbCr.rgb(y: 16, cb: 128, cr: 128, bt709: bt709, fullRange: false), 0, 0, 0)
            check(YCbCr.rgb(y: 235, cb: 128, cr: 128, bt709: bt709, fullRange: false), 1, 1, 1)
            check(YCbCr.rgb(y: 126, cb: 128, cr: 128, bt709: bt709, fullRange: false), 0.502, 0.502, 0.502)
        }
    }

    func testFullRangeBlackAndWhite() {
        check(YCbCr.rgb(y: 0, cb: 128, cr: 128, bt709: true, fullRange: true), 0, 0, 0)
        check(YCbCr.rgb(y: 255, cb: 128, cr: 128, bt709: true, fullRange: true), 1, 1, 1)
    }

    /// 纯色的码值取自测试图色条的理论值（BT.709 有限范围：红 63/102/240，绿 173/42/26，蓝 32/240/118）。
    func testBT709LimitedPrimaries() {
        check(YCbCr.rgb(y: 63, cb: 102, cr: 240, bt709: true, fullRange: false), 1, 0, 0)
        check(YCbCr.rgb(y: 173, cb: 42, cr: 26, bt709: true, fullRange: false), 0, 1, 0)
        check(YCbCr.rgb(y: 32, cb: 240, cr: 118, bt709: true, fullRange: false), 0, 0, 1)
    }

    /// BT.601 有限范围的红是 81/90/240；拿 709 的系数去解就不是纯红——两套系数确实不同。
    func testBT601DiffersFromBT709() {
        check(YCbCr.rgb(y: 81, cb: 90, cr: 240, bt709: false, fullRange: false), 1, 0, 0)
        let wrong = YCbCr.rgb(y: 81, cb: 90, cr: 240, bt709: true, fullRange: false)
        XCTAssertGreaterThan(abs(wrong.g), 0.03)
    }

    func testShaderParamsLayout() {
        let p = YCbCr.shaderParams(bt709: true, fullRange: false, lumaWidth: 2048)
        XCTAssertEqual(p.count, 8)
        XCTAssertEqual(p[0], 16.0 / 255.0, accuracy: 1e-6)
        XCTAssertEqual(p[1], 255.0 / 219.0, accuracy: 1e-6)
        XCTAssertEqual(p[2], 255.0 / 224.0, accuracy: 1e-6)
        XCTAssertEqual(p[3], 0.5 / 2048.0, accuracy: 1e-9)       // 色度取样右移半个亮度像素
        XCTAssertEqual(p[4], 1.5748, accuracy: 1e-4)
        XCTAssertEqual(p[5], 0.1873, accuracy: 1e-4)
        XCTAssertEqual(p[6], 0.4681, accuracy: 1e-4)
        XCTAssertEqual(p[7], 1.8556, accuracy: 1e-4)
        XCTAssertEqual(YCbCr.shaderParams(bt709: true, fullRange: true, lumaWidth: 0)[0...3], [0, 1, 1, 0])
    }
}

final class ReadbackTests: XCTestCase {
    func testClampAlignsToEvenAndStaysInside() {
        XCTAssertEqual(Readback.clamp([10, 20, 300, 400], width: 2048, height: 1536), Readback.Rect(x: 10, y: 20, w: 300, h: 400))
        XCTAssertEqual(Readback.clamp([11, 21, 301, 401], width: 2048, height: 1536), Readback.Rect(x: 10, y: 20, w: 300, h: 400))
        // 伸出画面的部分裁掉
        XCTAssertEqual(Readback.clamp([2040, 1530, 100, 100], width: 2048, height: 1536), Readback.Rect(x: 2040, y: 1530, w: 8, h: 6))
        // 整屏宽的一条：2048×32 没超上限
        XCTAssertEqual(Readback.clamp([0, 1424, 2048, 32], width: 2048, height: 1536), Readback.Rect(x: 0, y: 1424, w: 2048, h: 32))
    }

    /// 电脑端按矩形全等给回传配对：请求已是偶数且整个在画面内时，回的矩形必须和请求一模一样。
    func testClampKeepsAlignedInsideRequestUnchanged() {
        let requests: [[UInt16]] = [[0, 0, 2, 2], [10, 20, 300, 400], [0, 0, 512, 512], [0, 1424, 2048, 32],
                                    [2046, 1534, 2, 2], [1536, 1024, 512, 512], [0, 0, 2048, 128]]
        for q in requests {
            let r = Readback.clamp(q, width: 2048, height: 1536)
            XCTAssertEqual(r, Readback.Rect(x: Int(q[0]), y: Int(q[1]), w: Int(q[2]), h: Int(q[3])), "\(q)")
        }
    }

    func testClampRejectsWhatCannotBeSent() {
        XCTAssertNil(Readback.clamp([0, 0, 0, 10], width: 100, height: 100))          // 宽为 0
        XCTAssertNil(Readback.clamp([0, 0, 1, 10], width: 100, height: 100))          // 取偶之后宽为 0
        XCTAssertNil(Readback.clamp([100, 0, 10, 10], width: 100, height: 100))       // 起点在画面外
        XCTAssertNil(Readback.clamp([0, 100, 10, 10], width: 100, height: 100))
        XCTAssertNil(Readback.clamp([0, 0, 10], width: 100, height: 100))             // 不是 4 个数
        XCTAssertNil(Readback.clamp([0, 0, 1024, 258], width: 2048, height: 1536))    // 264192 像素，超过上限
        XCTAssertNotNil(Readback.clamp([0, 0, 512, 512], width: 2048, height: 1536))  // 正好 262144
        XCTAssertNil(Readback.clamp([0, 0, 65535, 65535], width: 2048, height: 1536)) // 收进画面后仍超上限
    }

    func testCopyNV12HonoursStrideAndOffsets() {
        // 8×8 的画面，亮度每行 10 字节（后 2 字节是填充），色度每行 12 字节（后 4 字节是填充）
        let width = 8, height = 8, lumaStride = 10, chromaStride = 12
        var luma = [UInt8](repeating: 0xEE, count: lumaStride * height)
        var chroma = [UInt8](repeating: 0xEE, count: chromaStride * height / 2)
        for y in 0..<height { for x in 0..<width { luma[y * lumaStride + x] = UInt8(y * 16 + x) } }
        for y in 0..<(height / 2) { for x in 0..<width { chroma[y * chromaStride + x] = UInt8(0x80 + y * 16 + x) } }
        let rect = Readback.clamp([2, 2, 4, 4], width: width, height: height)!
        let out = luma.withUnsafeBytes { l in
            chroma.withUnsafeBytes { c in
                Readback.copyNV12(luma: l.baseAddress!, lumaStride: lumaStride, chroma: c.baseAddress!, chromaStride: chromaStride, rect: rect)
            }
        }
        // 亮度：第 2~5 行的第 2~5 列；色度：第 1、2 行（对应亮度第 2~5 行）的第 2~5 字节。
        // 色度拷了两行：行步进写错（用了亮度的步进、或没乘行号）第二行就对不上
        XCTAssertEqual([UInt8](out), [0x22, 0x23, 0x24, 0x25, 0x32, 0x33, 0x34, 0x35,
                                      0x42, 0x43, 0x44, 0x45, 0x52, 0x53, 0x54, 0x55,
                                      0x92, 0x93, 0x94, 0x95, 0xA2, 0xA3, 0xA4, 0xA5])
        XCTAssertEqual(out.count, rect.w * rect.h * 3 / 2)
    }

    func testReadbackMessageRoundTrip() {
        let m = ReadbackMsg(epoch: 7, seq: 9, format: Readback.formatFullRange, x: 2, y: 4, w: 2, h: 2, pixels: Data([1, 2, 3, 4, 5, 6]))
        let msg = Wire.readback(m)
        XCTAssertEqual(Wire.header(msg.prefix(Wire.headerSize))?.type, Msg.measureResult.rawValue)
        XCTAssertEqual(Wire.parseReadback(msg.dropFirst(Wire.headerSize)), m)
        XCTAssertNil(Wire.parseReadback(msg.dropFirst(Wire.headerSize).dropLast(1)))
        XCTAssertNil(Wire.parseReadback(Data()))
        XCTAssertNil(Wire.parseReadback(Data([1, 0, 0])))   // 亮度探测结果不是回传
    }
}
