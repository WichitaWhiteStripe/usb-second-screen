import unittest

from usbscreen import video
from usbscreen.flv import FlvError, FlvSplitter, parse_avcc

SPS, PPS = b"\x67\x64\x00\x32\xac", b"\x68\xee\x3c\x80"
IDR, P1, P2 = b"\x65\x88\x80\x01", b"\x41\x9a\x01", b"\x41\x9b\x02\x03"
SC = b"\x00\x00\x00\x01"

HEADER = b"FLV\x01\x01" + (9).to_bytes(4, "big") + bytes(4)  # 文件头 + 第一个 PreviousTagSize


def tag(kind, body, ts=0):
    """一个完整的 tag：11 字节头 + 内容 + 4 字节 PreviousTagSize。"""
    head = bytes([kind]) + len(body).to_bytes(3, "big") + (ts & 0xFFFFFF).to_bytes(3, "big") + bytes([ts >> 24]) + bytes(3)
    return head + body + (11 + len(body)).to_bytes(4, "big")


def avcc(sps=(SPS,), pps=(PPS,), size_len=4):
    rec = bytes([1, 0x64, 0, 0x32, 0xFC | (size_len - 1), 0xE0 | len(sps)])
    for s in sps:
        rec += len(s).to_bytes(2, "big") + s
    rec += bytes([len(pps)])
    for s in pps:
        rec += len(s).to_bytes(2, "big") + s
    return rec


def seq_header(**kw):
    return tag(9, b"\x17\x00\x00\x00\x00" + avcc(**kw))


def frame(nals, key=False, size_len=4, ts=0):
    body = bytes([0x17 if key else 0x27, 1, 0, 0, 0]) + b"".join(len(n).to_bytes(size_len, "big") + n for n in nals)
    return tag(9, body, ts)


STREAM = HEADER + tag(18, b"\x02\x00\x0aonMetaData") + seq_header() + frame([IDR], key=True) + frame([P1], ts=16) + frame([P2], ts=33)
WANT = [SC + SPS + SC + PPS + SC + IDR, SC + P1, SC + P2]


class FlvSplitterTest(unittest.TestCase):
    def test_whole_stream_gives_annexb_frames_with_parameter_sets_on_the_first(self):
        s = FlvSplitter()
        self.assertEqual(s.feed(STREAM), WANT)
        self.assertEqual(s.flush(), [])

    def test_any_chunking_gives_the_same_frames(self):
        for step in (1, 2, 3, 7, 11, 13, 64):
            with self.subTest(step):
                s, got = FlvSplitter(), []
                for i in range(0, len(STREAM), step):
                    got += s.feed(STREAM[i:i + step])
                self.assertEqual(got, WANT)

    def test_frame_is_handed_over_as_soon_as_its_last_byte_arrives(self):
        # 这就是换封装的目的：不等后面那 4 字节的 PreviousTagSize，更不等下一帧
        s = FlvSplitter()
        self.assertEqual(s.feed(HEADER + seq_header()), [])
        idr = frame([IDR], key=True)
        self.assertEqual(s.feed(idr[:-5]), [])              # 内容还差一个字节
        self.assertEqual(s.feed(idr[-5:-4]), [WANT[0]])     # 内容的最后一个字节到了：立刻交
        self.assertEqual(s.feed(idr[-4:]), [])
        p = frame([P1])
        self.assertEqual(s.feed(p[:-4]), [WANT[1]])

    def test_downstream_split_frame_sees_the_same_thing_as_with_raw_annexb(self):
        s = FlvSplitter()
        first, second, _ = s.feed(STREAM)
        self.assertEqual(video.split_frame(first), (SPS, PPS, [IDR], True))
        self.assertEqual(video.split_frame(second), (None, None, [P1], False))

    def test_multi_slice_frames_and_non_slice_nals_stay_in_one_frame(self):
        sei = b"\x06\x05\x01\x80"
        s = FlvSplitter()
        got = s.feed(HEADER + seq_header() + frame([sei, IDR, IDR + b"\x09"], key=True))
        self.assertEqual(got, [SC + SPS + SC + PPS + SC + sei + SC + IDR + SC + IDR + b"\x09"])
        self.assertEqual(video.split_frame(got[0])[2], [IDR, IDR + b"\x09"])

    def test_nal_length_size_comes_from_the_sequence_header(self):
        s = FlvSplitter()
        got = s.feed(HEADER + seq_header(size_len=2) + frame([IDR], key=True, size_len=2) + frame([P1], size_len=2))
        self.assertEqual(got, WANT[:2])

    def test_a_new_sequence_header_is_attached_to_the_next_frame_only(self):
        s = FlvSplitter()
        sps2 = b"\x67\x4d\x00\x28"
        got = s.feed(STREAM + seq_header(sps=(sps2,)) + frame([IDR], key=True) + frame([P1]))
        self.assertEqual(got[3:], [SC + sps2 + SC + PPS + SC + IDR, SC + P1])

    def test_audio_script_and_end_of_sequence_tags_are_skipped(self):
        s = FlvSplitter()
        data = HEADER + tag(8, b"\xaf\x00\x12\x10") + seq_header() + frame([IDR], key=True) + tag(9, b"\x17\x02\x00\x00\x00")
        self.assertEqual(s.feed(data), WANT[:1])

    def test_header_longer_than_nine_bytes_is_honoured(self):
        s = FlvSplitter()
        head = b"FLV\x01\x01" + (12).to_bytes(4, "big") + b"abc" + bytes(4)
        self.assertEqual(s.feed(head + seq_header() + frame([IDR], key=True)), WANT[:1])

    def test_incomplete_tail_is_dropped_on_flush(self):
        s = FlvSplitter()
        self.assertEqual(s.feed(STREAM[:-10]), WANT[:2])
        self.assertEqual(s.flush(), [])
        self.assertEqual(s.feed(b""), [])

    def test_garbage_raises(self):
        cases = {
            "不是 FLV": b"\x00\x00\x00\x01\x67\x64\x00\x32\xac\x00",
            "不是 H.264": HEADER + tag(9, b"\x12\x00\x00\x00\x00\x01"),
            "视频 tag 太短": HEADER + tag(9, b"\x17\x01"),
            "NAL 长度超出": HEADER + seq_header() + tag(9, b"\x17\x01\x00\x00\x00" + (99).to_bytes(4, "big") + IDR),
            "NAL 长度为 0": HEADER + seq_header() + tag(9, b"\x17\x01\x00\x00\x00" + bytes(4)),
            "长度字段不完整": HEADER + seq_header() + tag(9, b"\x17\x01\x00\x00\x00" + b"\x00\x00"),
            "tag 过大": HEADER + bytes([9]) + (5 * 1024 * 1024).to_bytes(3, "big") + bytes(7),
            "参数集版本": HEADER + tag(9, b"\x17\x00\x00\x00\x00" + b"\x02" + avcc()[1:]),
            "参数集截断": HEADER + tag(9, b"\x17\x00\x00\x00\x00" + avcc()[:-2]),
        }
        for name, data in cases.items():
            with self.subTest(name):
                with self.assertRaises(FlvError):
                    FlvSplitter().feed(data)

    def test_parse_avcc(self):
        self.assertEqual(parse_avcc(avcc()), (4, [SPS], [PPS]))
        self.assertEqual(parse_avcc(avcc(sps=(SPS, SPS + b"\x01"), pps=(PPS, PPS), size_len=1)),
                         (1, [SPS, SPS + b"\x01"], [PPS, PPS]))
        for bad in (b"", avcc()[:6], avcc()[:8]):
            with self.assertRaises(FlvError):
                parse_avcc(bad)

    def test_tag_without_nals_keeps_parameter_sets_for_the_next_frame(self):
        s = FlvSplitter()
        got = s.feed(HEADER + seq_header() + tag(9, b"\x17\x01\x00\x00\x00") + frame([IDR], key=True))
        self.assertEqual(got, WANT[:1])


if __name__ == "__main__":
    unittest.main()
