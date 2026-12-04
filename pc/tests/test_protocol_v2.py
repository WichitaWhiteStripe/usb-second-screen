import json
import os
import random
import unittest

from usbscreen import protocol as p

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with open(os.path.join(ROOT, "shared", "protocol-v2-vectors.json"), encoding="utf-8") as f:
    VECTORS = {v["name"]: v for v in json.load(f)}

H = bytes.fromhex


def build(name, f):
    """按样例里的字段，用电脑端的编码函数拼出整条消息。"""
    if name.startswith("cursor"):
        return p.pack(p.CURSOR, f["x"], f["y"], f["visible"], f["t"])
    if name == "ping":
        return p.pack(p.PING, f["seq"], f["t"])
    if name == "pong":
        return p.pack(p.PONG, f["seq"], f["t"], f["t_rx"])
    if name.startswith("keyframe"):
        return p.pack(p.KEYFRAME, f["reason"], f["code"], f["epoch"])
    if name == "pause":
        return p.pack(p.PAUSE, f["reason"])
    if name == "resume":
        return p.encode(p.RESUME)
    if name.startswith("ack"):
        return p.pack(p.ACK, f["epoch"], f["seq"], f["t_recv"], f["t_decoded"], f["t_present"])
    if name.startswith("measure"):
        return p.pack_measure(f["mode"], f.get("rect"))
    if name == "luma":
        return p.pack_luma(f["epoch"], f["seq"], f["luma"], f["t_recv"], f["t_decoded"], f["t_present"])
    if name.startswith("bye"):
        return p.pack_bye(f["reason"], f["text"])
    if name == "config":
        return p.pack_config(f["epoch"], f["width"], f["height"], f["fps"], f["matrix"], f["full_range"],
                             H(f["sps"]), H(f["pps"]))
    if name.startswith("frame"):
        return p.pack_frame(f["epoch"], f["seq"], f["flags"], f["t_out"], [H(n) for n in f["nals"]], H(f["damage"]))
    if name.startswith("hello"):
        return p.pack_hello(f)
    if name.startswith("readback"):
        return p.pack_readback(f["epoch"], f["seq"], f["format"], f["x"], f["y"], f["w"], f["h"], H(f["pixels"]))
    raise KeyError(name)


class VectorTest(unittest.TestCase):
    def test_every_vector_encodes_to_the_shared_bytes(self):
        self.assertEqual(len(VECTORS), 25)
        for name, v in VECTORS.items():
            with self.subTest(name):
                msg = build(name, v["fields"])
                self.assertEqual(msg.hex(), v["hex"])
                self.assertEqual(msg[0], v["type"])

    def payload(self, name):
        return H(VECTORS[name]["hex"])[5:]

    def test_decoders_return_the_shared_fields(self):
        f = VECTORS["ack"]["fields"]
        self.assertEqual(p.unpack(p.ACK, self.payload("ack")),
                         (f["epoch"], f["seq"], f["t_recv"], f["t_decoded"], f["t_present"]))
        self.assertEqual(p.unpack(p.KEYFRAME, self.payload("keyframe")), (1, -12909, 3))
        self.assertEqual(p.unpack(p.CURSOR, self.payload("cursor")), (0.25, 0.5, 1, VECTORS["cursor"]["fields"]["t"]))
        self.assertEqual(p.unpack_hello(self.payload("hello")), VECTORS["hello"]["fields"])
        shown = p.unpack_hello(self.payload("hello_display"))                 # 显示选项：握手里的两个可选字段
        self.assertEqual((shown["display"], shown["queue"]), ("metal", 1))
        self.assertIn(shown["display"], p.DISPLAYS)
        self.assertIn(shown["queue"], p.QUEUES)
        self.assertEqual((p.DISPLAYS, p.QUEUES), (("immediate", "layer", "timed", "contents", "metal"), (1, 2)))
        self.assertEqual(p.unpack_bye(self.payload("bye")), (2, "被新会话顶掉"))
        self.assertEqual(p.unpack_measure(self.payload("measure_luma_on")), (1, None))
        self.assertEqual(p.unpack_measure(self.payload("measure_rect")), (2, (10, 20, 300, 400)))
        f = VECTORS["luma"]["fields"]
        self.assertEqual(p.unpack_luma(self.payload("luma")),
                         (f["epoch"], f["seq"], f["luma"], f["t_recv"], f["t_decoded"], f["t_present"]))
        self.assertEqual(p.unpack_config(self.payload("config")),
                         (3, 1600, 1200, 60, 0, 0, H("6764002a"), H("68ee3c80")))
        f = VECTORS["frame"]["fields"]
        self.assertEqual(p.unpack_frame(self.payload("frame")),
                         (3, 258, 1, f["t_out"], b"", [H("6588840a"), H("419a02")]))

    def test_fixed_messages_ignore_trailing_optional_bytes(self):
        self.assertEqual(p.unpack(p.PAUSE, b"\x02extra"), (2,))


class MalformedTest(unittest.TestCase):
    def test_short_or_garbled_payloads_raise_protocol_error(self):
        cases = [lambda: p.unpack(p.ACK, b"\x00" * 5), lambda: p.unpack_hello(b"{oops"),
                 lambda: p.unpack_hello(b"[1]"), lambda: p.unpack_hello(b"\xff\xfe"), lambda: p.unpack_bye(b""),
                 lambda: p.unpack_measure(b""), lambda: p.unpack_luma(b"\x01\x00"),
                 lambda: p.unpack_config(b"\x00" * 9), lambda: p.unpack_config(b"\x00" * 9 + b"\x00\x05ab"),
                 lambda: p.unpack_frame(b"\x00" * 3), lambda: p.unpack_frame(b"\x00" * 17 + b"\x00\x00\x00\x09ab")]
        for i, c in enumerate(cases):
            with self.subTest(i), self.assertRaises(p.ProtocolError):
                c()

    def test_protocol_error_is_a_connection_error(self):
        self.assertTrue(issubclass(p.ProtocolError, ConnectionError))

    def test_luma_decoder_returns_none_for_other_modes(self):
        self.assertIsNone(p.unpack_luma(b"\x02abc"))


class ReaderTest(unittest.TestCase):
    def test_arbitrarily_split_stream_yields_same_messages(self):
        msgs = [H(v["hex"]) for v in VECTORS.values()] + [p.encode(200, b"unknown type"), p.encode(p.STATS, b"{}")]
        stream = b"".join(msgs)
        want = [(m[0], m[5:]) for m in msgs]
        rnd = random.Random(1)
        for _ in range(50):
            r, got, i = p.MessageReader(), [], 0
            while i < len(stream):
                n = rnd.randint(1, 40)
                got += r.feed(stream[i:i + n])
                i += n
            self.assertEqual(got, want)

    def test_length_cap(self):
        r = p.MessageReader()
        self.assertEqual(r.feed(b"\x04" + (p.MAX_LEN).to_bytes(4, "big")), [])  # 正好等于上限：允许，等内容
        with self.assertRaises(p.ProtocolError):
            p.MessageReader().feed(b"\x04" + (p.MAX_LEN + 1).to_bytes(4, "big"))

    def test_constants(self):
        self.assertEqual((p.VERSION, p.MAX_LEN), (2, 4 * 1024 * 1024))
        self.assertEqual((p.CURSOR, p.PING, p.PONG, p.VIDEO, p.STATS, p.HELLO, p.KEYFRAME, p.PAUSE, p.RESUME, p.ACK,
                          p.MEASURE, p.MEASURE_RESULT, p.BYE, p.CONFIG), (1, 2, 3, 4, 5, 8, 9, 10, 11, 12, 13, 14, 15, 16))


with open(os.path.join(ROOT, "shared", "protocol-v2-malformed.json"), encoding="utf-8") as f:
    MALFORMED = json.load(f)

DECODERS = {
    "ack": lambda b: p.unpack(p.ACK, b), "cursor": lambda b: p.unpack(p.CURSOR, b), "hello": p.unpack_hello,
    "bye": p.unpack_bye, "measure": p.unpack_measure, "luma": p.unpack_luma, "config": p.unpack_config,
    "frame": p.unpack_frame, "reader": lambda b: p.MessageReader().feed(b), "readback": p.unpack_readback,
}


class SharedMalformedTest(unittest.TestCase):
    def test_every_shared_malformed_vector_is_rejected(self):
        self.assertEqual(len(MALFORMED), 32)
        for v in MALFORMED:
            with self.subTest(v["name"]), self.assertRaises(p.ProtocolError):
                DECODERS[v["decoder"]](H(v["payload_hex"]))


class HardeningTest(unittest.TestCase):
    def test_frame_damage_longer_than_payload(self):
        with self.assertRaises(p.ProtocolError):
            p.unpack_frame(b"\x00" * 15 + b"\x00\x05" + b"ab")

    def test_hello_rejects_non_finite_and_deep_nesting(self):
        for raw in (b'{"a":NaN}', b'{"a":Infinity}', b"[" * 100000):
            with self.subTest(raw[:12]), self.assertRaises(p.ProtocolError):
                p.unpack_hello(raw)

    def test_measure_partial_rect_rejected_but_mode_only_ok(self):
        with self.assertRaises(p.ProtocolError):
            p.unpack_measure(b"\x02\x00\x0a")
        self.assertEqual(p.unpack_measure(b"\x00"), (0, None))

    def test_luma_empty_payload_rejected(self):
        with self.assertRaises(p.ProtocolError):
            p.unpack_luma(b"")

    def test_vectors_with_top_bit_fields_decode_unsigned(self):
        v = VECTORS["ack_no_present"]
        self.assertEqual(p.unpack(p.ACK, H(v["hex"])[5:])[:2], (0x8001, 0x80000001))
        self.assertEqual(v["fields"]["t_present"], 0)
        fr = p.unpack_frame(H(VECTORS["frame_damage"]["hex"])[5:])
        self.assertEqual((fr[0], fr[1], fr[4], fr[5]), (0x8001, 0x80000001, H("0102"), [H("419a02")]))

    def test_hello_ipad_decodes_to_fields(self):
        for n in ("hello_ipad", "hello_video"):
            self.assertEqual(p.unpack_hello(H(VECTORS[n]["hex"])[5:]), VECTORS[n]["fields"])


class ReadbackTest(unittest.TestCase):
    def test_round_trip_matches_shared_vector(self):
        v = VECTORS["readback"]
        got = p.unpack_readback(H(v["hex"])[5:])
        self.assertEqual(got, (3, 258, p.READBACK_NV12_VIDEO, 10, 20, 4, 2, H(v["fields"]["pixels"])))
        self.assertEqual(p.pack_readback(*got).hex(), v["hex"])
        corner = p.unpack_readback(H(VECTORS["readback_full_range_corner"]["hex"])[5:])
        self.assertEqual(corner[:7], (0x8001, 0x80000001, p.READBACK_NV12_FULL, 2046, 1534, 2, 2))

    def test_luma_result_is_not_a_readback_and_vice_versa(self):
        self.assertIsNone(p.unpack_readback(H(VECTORS["luma"]["hex"])[5:]))
        self.assertIsNone(p.unpack_luma(H(VECTORS["readback"]["hex"])[5:]))

    def test_block_over_the_pixel_limit_is_rejected(self):
        w, h = 1024, 258                                     # 264192 像素，超过 262144
        with self.assertRaises(p.ProtocolError):
            p.unpack_readback(p.pack_readback(1, 0, 1, 0, 0, w, h, bytes(w * h * 3 // 2))[5:])
        w, h = 512, 512                                      # 正好 262144，可以
        self.assertEqual(p.unpack_readback(p.pack_readback(1, 0, 1, 0, 0, w, h, bytes(w * h * 3 // 2))[5:])[5:7], (w, h))

    def test_measure_request_for_a_block(self):
        self.assertEqual(p.unpack_measure(p.pack_measure(p.MEASURE_READBACK, (10, 20, 300, 400))[5:]),
                         (2, (10, 20, 300, 400)))


class HelloLimitsTest(unittest.TestCase):
    def test_depth_16_ok_17_rejected(self):
        ok = b'{"a":' + b"[" * 15 + b"]" * 15 + b"}"
        self.assertIn("a", p.unpack_hello(ok))
        with self.assertRaises(p.ProtocolError):
            p.unpack_hello(b'{"a":' + b"[" * 16 + b"]" * 16 + b"}")

    def test_brackets_inside_strings_do_not_count(self):
        raw = b'{"a":"' + b"[" * 40 + b'\\"[["}'
        self.assertEqual(p.unpack_hello(raw)["a"], "[" * 40 + '"[[')

    def test_bracket_after_escaped_quote_does_not_count(self):
        # 转义引号之后仍在字符串里；不处理转义时字符串会提前结束，后面的 17 个 [ 被当成嵌套而被拒
        raw = b'{"a":"\\"' + b"[" * 17 + b'"}'
        self.assertEqual(p.unpack_hello(raw)["a"], '"' + "[" * 17)

    def test_many_sibling_arrays_pass(self):
        raw = b'{"a":[' + b",".join([b"[]"] * 20) + b"]}"
        self.assertEqual(p.unpack_hello(raw)["a"], [[]] * 20)

    def test_length_limit_and_nul(self):
        pad = b'{"a":"' + b"x" * (p.HELLO_MAX_LEN - 8) + b'"}'
        self.assertEqual(len(pad), p.HELLO_MAX_LEN)
        self.assertEqual(len(p.unpack_hello(pad)["a"]), p.HELLO_MAX_LEN - 8)
        with self.assertRaises(p.ProtocolError):
            p.unpack_hello(b'{"a":"' + b"x" * (p.HELLO_MAX_LEN - 7) + b'"}')
        with self.assertRaises(p.ProtocolError):
            p.unpack_hello(b'{"a":"\x00"}')


if __name__ == "__main__":
    unittest.main()
