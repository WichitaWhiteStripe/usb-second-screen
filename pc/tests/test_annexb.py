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


if __name__ == "__main__":
    unittest.main()
