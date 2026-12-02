import time
import unittest
from usbscreen.annexb import AccessUnitSplitter

SPS = b"\x00\x00\x00\x01\x67\x64"
PPS = b"\x00\x00\x00\x01\x68\xee"
IDR = b"\x00\x00\x00\x01\x65\x88\x80\x01"   # first_mb_in_slice=0（第 2 字节最高位为 1）
P1 = b"\x00\x00\x00\x01\x41\x9a\x01"         # 新一帧的 P 片（结尾非 0，否则会和下一个 3 字节起始码拼成 4 字节起始码）
P2 = b"\x00\x00\x01\x41\x9b\x00"             # 3 字节起始码


class SplitterTest(unittest.TestCase):
    def test_groups_parameter_sets_with_first_slice(self):
        s = AccessUnitSplitter()
        out = s.feed(SPS + PPS + IDR + P1 + P2) + s.flush()
        self.assertEqual(out, [SPS + PPS + IDR, P1, P2])

    def test_byte_by_byte_feeding_gives_same_result(self):
        s = AccessUnitSplitter()
        data = SPS + PPS + IDR + P1 + P2
        out = []
        for i in range(len(data)):
            out += s.feed(data[i:i + 1])
        out += s.flush()
        self.assertEqual(out, [SPS + PPS + IDR, P1, P2])

    def test_emits_frame_as_soon_as_next_frame_header_arrives(self):
        s = AccessUnitSplitter()
        out = s.feed(SPS + PPS + IDR + P1[:6])
        self.assertEqual(out, [SPS + PPS + IDR])
        out += s.feed(P1[6:] + P2) + s.flush()
        self.assertEqual(out, [SPS + PPS + IDR, P1, P2])

    def test_empty_nal_is_dropped(self):
        s = AccessUnitSplitter()
        out = s.feed(SPS + PPS + IDR + b"\x00\x00\x01" + P1 + P2) + s.flush()
        self.assertEqual(out, [SPS + PPS + IDR, P1, P2])

    def test_flush_ignores_truncated_start_code(self):
        for tail in (b"\x00\x00\x00", b"\x00\x00\x01"):
            s = AccessUnitSplitter()
            self.assertEqual(s.feed(IDR + tail) + s.flush(), [IDR])

    def test_start_code_split_across_every_boundary(self):
        data = SPS + PPS + IDR + P1 + P2
        want = [SPS + PPS + IDR, P1, P2]
        for cut in range(1, len(data)):
            s = AccessUnitSplitter()
            out = s.feed(data[:cut]) + s.feed(data[cut:]) + s.flush()
            self.assertEqual(out, want, f"cut={cut}")

    def test_large_stream_in_64k_chunks_is_fast(self):
        # 约 2 MB：一个 400 KB 的 IDR + 60 个 30 KB 的 P；负载用 1..255 循环，不含 00
        def payload(n):
            return bytes((i % 255) + 1 for i in range(n))
        idr = b"\x00\x00\x00\x01\x65\x88" + payload(400_000)
        p = b"\x00\x00\x00\x01\x41\x9a" + payload(30_000)
        data = idr + p * 60
        s = AccessUnitSplitter()
        t0 = time.perf_counter()
        out = []
        for i in range(0, len(data), 65536):
            out += s.feed(data[i:i + 65536])
        out += s.flush()
        dt = time.perf_counter() - t0
        self.assertEqual(len(out), 61)
        self.assertEqual(b"".join(out), data)
        self.assertLess(dt, 0.2)


if __name__ == "__main__":
    unittest.main()
