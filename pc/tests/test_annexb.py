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


if __name__ == "__main__":
    unittest.main()
