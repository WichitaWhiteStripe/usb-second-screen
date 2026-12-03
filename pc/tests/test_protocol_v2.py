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
    if name == "cursor":
        return p.pack(p.CURSOR, f["x"], f["y"], f["visible"], f["t"])
    if name == "ping":
        return p.pack(p.PING, f["seq"], f["t"])
    if name == "pong":
        return p.pack(p.PONG, f["seq"], f["t"], f["t_rx"])
    if name == "keyframe":
        return p.pack(p.KEYFRAME, f["reason"], f["code"], f["epoch"])
    if name == "pause":
        return p.pack(p.PAUSE, f["reason"])
    if name == "resume":
        return p.encode(p.RESUME)
    if name == "ack":
        return p.pack(p.ACK, f["epoch"], f["seq"], f["t_recv"], f["t_decoded"], f["t_present"])
    if name in ("measure_luma_on", "measure_rect"):
        return p.pack_measure(f["mode"], f.get("rect"))
    if name == "luma":
        return p.pack_luma(f["epoch"], f["seq"], f["luma"], f["t_recv"], f["t_decoded"], f["t_present"])
    if name == "bye":
        return p.pack_bye(f["reason"], f["text"])
    if name == "config":
        return p.pack_config(f["epoch"], f["width"], f["height"], f["fps"], f["matrix"], f["full_range"],
                             H(f["sps"]), H(f["pps"]))
    if name == "frame":
        return p.pack_frame(f["epoch"], f["seq"], f["flags"], f["t_out"], [H(n) for n in f["nals"]], H(f["damage"]))
    if name == "hello":
        return p.pack_hello(f)
    raise KeyError(name)


class VectorTest(unittest.TestCase):
    def test_every_vector_encodes_to_the_shared_bytes(self):
        self.assertEqual(len(VECTORS), 14)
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


if __name__ == "__main__":
    unittest.main()
