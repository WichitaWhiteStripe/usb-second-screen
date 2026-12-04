import json
import os
import tempfile
import unittest
from unittest import mock

from usbscreen import annexb, video

SPS = b"\x00\x00\x00\x01\x67\x64\x00\x2a"
PPS = b"\x00\x00\x00\x01\x68\xee\x3c\x80"
SEI = b"\x00\x00\x01\x06\x05\x01\x80"
IDR = b"\x00\x00\x00\x01\x65\x88\x80\x01"
P1 = b"\x00\x00\x00\x01\x41\x9a\x01"
P2 = b"\x00\x00\x01\x41\x9b\x01"


class NalUnitsTest(unittest.TestCase):
    def test_strips_3_and_4_byte_start_codes(self):
        self.assertEqual(annexb.nal_units(SPS + PPS + SEI + IDR + P2),
                         [SPS[4:], PPS[4:], SEI[3:], IDR[4:], P2[3:]])

    def test_empty_and_garbage(self):
        self.assertEqual(annexb.nal_units(b""), [])
        self.assertEqual(annexb.nal_units(b"\x12\x34"), [])
        self.assertEqual(annexb.nal_units(b"\x00\x00\x01" + P1), [P1[4:]])   # 空 NAL 丢弃


    def test_trailing_zero_bytes_stripped(self):
        au = b"\x00\x00\x00\x01\x41\x9a\x01\x00\x00\x00\x00\x01\x41\x9b"
        self.assertEqual(annexb.nal_units(au), [b"\x41\x9a\x01", b"\x41\x9b"])
        self.assertEqual(annexb.nal_units(b"\x00\x00\x01\x00\x00\x00\x01\x41"), [b"\x41"])


class SplitFrameTest(unittest.TestCase):
    def test_idr_frame_gives_parameter_sets_and_slices_only(self):
        self.assertEqual(video.split_frame(SPS + PPS + SEI + IDR), (SPS[4:], PPS[4:], [IDR[4:]], True))

    def test_p_frame(self):
        self.assertEqual(video.split_frame(P1), (None, None, [P1[4:]], False))

    def test_frame_without_slices(self):
        self.assertEqual(video.split_frame(SEI), (None, None, [], False))


class FfmpegCmdV2Test(unittest.TestCase):
    def test_no_periodic_keyframes_and_fps_parameter(self):
        cmd = video.ffmpeg_cmd("ffmpeg.exe", 1, fps=30, capture="cpu709", container="h264")
        joined = " ".join(cmd)
        self.assertIn(f"-g {video.GOP}", joined)
        self.assertGreaterEqual(video.GOP, 36000)   # 至少 10 分钟才可能有一个完整帧，等于没有周期关键帧
        self.assertIn("ddagrab=output_idx=1:framerate=30:draw_mouse=0,hwdownload,format=bgra,"
                      "scale=out_color_matrix=bt709:out_range=limited:threads=4,format=nv12", joined)
        self.assertIn("-b:v 25M", joined)
        self.assertEqual(cmd[-3:], ["-f", "h264", "pipe:1"])


class StreamTapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "dumps")

    def test_without_directory_does_nothing(self):
        tap = video.StreamTap(None, record=True)
        self.addCleanup(tap.close)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        self.assertIsNone(tap.dump("x"))

    def test_dump_swallows_oserror(self):
        blocker = os.path.join(self.tmp.name, "afile")
        open(blocker, "w").close()
        tap = video.StreamTap(blocker)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        self.assertIsNone(tap.dump("x"))

    def test_record_write_failure_does_not_raise_and_dump_still_works(self):
        tap = video.StreamTap(self.dir, record=True)
        self.addCleanup(tap.close)
        tap.start_epoch()
        tap.add(0, 0, SPS + PPS + IDR)
        bad = mock.Mock()
        bad.write.side_effect = OSError("disk full")
        tap._file.close()
        tap._file = bad
        tap.add(1, 10, P1)                 # 不抛
        self.assertIsNone(tap._file)
        tap.add(2, 20, P2)
        with open(tap.dump("w"), "rb") as f:
            self.assertEqual(f.read(), SPS + PPS + IDR + P1 + P2)

    def test_record_open_failure_does_not_raise(self):
        blocker = os.path.join(self.tmp.name, "afile")
        open(blocker, "w").close()
        tap = video.StreamTap(blocker, record=True)
        self.addCleanup(tap.close)
        tap.start_epoch()
        tap.add(0, 0, IDR)

    def _make(self, name, mtime, full=False):
        stem = os.path.join(self.dir, name)
        os.makedirs(self.dir, exist_ok=True)
        for ext in ([".json", ".h264"] + (["-full.h264"] if full else [])):
            with open(stem + ext, "wb") as f:
                f.write(b"x")
            os.utime(stem + ext, (mtime, mtime))

    def test_cleanup_does_not_delete_other_dumps_sharing_a_tag_prefix(self):
        tap = video.StreamTap(self.dir)
        tap.MAX_DUMPS = 2
        self._make("decode-error-20200101-000000-e9-s1-c-1", 1000)
        self._make("decode-error-20200101-000000-e9-s1-c-12", 2000, full=True)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        self.assertIsNotNone(tap.dump("new"))
        names = os.listdir(self.dir)
        self.assertFalse(any("-c-1." in n or n.endswith("-c-1.h264") for n in names))
        self.assertIn("decode-error-20200101-000000-e9-s1-c-12.json", names)
        self.assertIn("decode-error-20200101-000000-e9-s1-c-12-full.h264", names)

    def test_cleanup_orders_by_mtime_not_name(self):
        tap = video.StreamTap(self.dir)
        tap.MAX_DUMPS = 2
        self._make("decode-error-29990101-000000-e10", 1000)
        self._make("decode-error-29990101-000000-e5", 2000)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        new = tap.dump("new")
        names = os.listdir(self.dir)
        self.assertTrue(os.path.exists(new))
        self.assertIn("decode-error-29990101-000000-e5.json", names)
        self.assertNotIn("decode-error-29990101-000000-e10.json", names)

    def test_cleanup_works_when_directory_has_glob_characters(self):
        self.dir = os.path.join(self.tmp.name, "dumps[1]")
        tap = video.StreamTap(self.dir)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        for i in range(7):
            tap.dump(f"n{i}")
        self.assertEqual(len([n for n in os.listdir(self.dir) if n.endswith(".json")]), 5)

    def test_dump_is_first_frame_plus_last_two_seconds(self):
        tap = video.StreamTap(self.dir)
        tap.start_epoch()
        self.assertIsNone(tap.dump("empty"))
        tap.add(0, 0, SPS + PPS + IDR)
        tap.add(1, 1_000_000, P1)
        tap.add(2, 2_500_000, P2)          # 第 0 帧离它超过 2 秒，被挤出环
        path = tap.dump("e1-s2-c-12909")
        self.assertTrue(path.endswith("-e1-s2-c-12909.h264"))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), SPS + PPS + IDR + P1 + P2)
        with open(path[:-5] + ".json", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["frames"], [[1, 1_000_000, len(P1)], [2, 2_500_000, len(P2)]])

    def test_head_not_duplicated_when_still_in_ring(self):
        tap = video.StreamTap(self.dir)
        tap.start_epoch()
        tap.add(0, 0, SPS + PPS + IDR)
        tap.add(1, 10, P1)
        with open(tap.dump("a"), "rb") as f:
            self.assertEqual(f.read(), SPS + PPS + IDR + P1)

    def test_new_epoch_forgets_old_frames(self):
        tap = video.StreamTap(self.dir)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        tap.start_epoch()
        self.assertIsNone(tap.dump("x"))

    def test_record_keeps_full_epoch_and_renames_on_dump(self):
        tap = video.StreamTap(self.dir, record=True)
        tap.start_epoch()
        tap.add(0, 0, SPS + PPS + IDR)
        tap.add(1, 5_000_000, P1)
        self.addCleanup(tap.close)
        path = tap.dump("r")
        with open(path[:-5] + "-full.h264", "rb") as f:
            self.assertEqual(f.read(), SPS + PPS + IDR + P1)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "epoch-current.h264")))

    def test_keeps_only_five_dumps(self):
        tap = video.StreamTap(self.dir)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        for i in range(7):
            # 文件名里的时间只到秒，用 tag 保证次序
            self.assertIsNotNone(tap.dump(f"n{i}"))
        names = sorted(os.listdir(self.dir))
        self.assertEqual(len([n for n in names if n.endswith(".json")]), 5)
        self.assertEqual(len([n for n in names if n.endswith(".h264")]), 5)
        self.assertTrue(any(n.endswith("-n6.json") for n in names))
        self.assertFalse(any(n.endswith("-n0.json") or n.endswith("-n1.json") for n in names))


if __name__ == "__main__":
    unittest.main()
