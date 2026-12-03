import argparse
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

from usbscreen import __main__ as m
from usbscreen import display, session, usbmux, video


class FileSourceTest(unittest.TestCase):
    SPS, PPS = b"\x00\x00\x00\x01\x67\x64\x00\x2a", b"\x00\x00\x00\x01\x68\xee\x3c\x80"
    IDR, P1, P2 = b"\x00\x00\x00\x01\x65\x88\x80\x01", b"\x00\x00\x00\x01\x41\x9a\x01", b"\x00\x00\x00\x01\x41\x9a\x02"

    def make(self, data, **kw):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "clip.h264")
        with open(path, "wb") as f:
            f.write(data)
        return video.FileSource(path, **kw)

    def test_frames_in_order_then_ends_when_not_looping(self):
        src = self.make(self.SPS + self.PPS + self.IDR + self.P1 + self.P2, fps=500, loop=False)
        self.assertEqual(list(src.frames()), [self.SPS + self.PPS + self.IDR, self.P1, self.P2])
        self.assertEqual((src.returncode, src.stderr_tail()), (0, ""))

    def test_loops_from_the_keyframe_and_close_stops_it(self):
        src = self.make(self.SPS + self.PPS + self.IDR + self.P1, fps=500)
        got = []
        for au in src.frames():
            got.append(au)
            if len(got) == 5:
                src.close()
        self.assertEqual(got, [self.SPS + self.PPS + self.IDR, self.P1] * 2 + [self.SPS + self.PPS + self.IDR])
        self.assertIsNone(src.returncode)

    def test_paced_by_fps_not_by_how_fast_the_consumer_reads(self):
        src = self.make(self.SPS + self.PPS + self.IDR + self.P1 * 9, fps=50, loop=False)
        t0 = time.monotonic()
        n = sum(1 for _ in src.frames())
        self.assertEqual(n, 10)
        self.assertGreaterEqual(time.monotonic() - t0, 0.17)   # 10 帧、50 帧每秒：最后一帧在 0.18 秒处

    def test_close_interrupts_the_wait_between_frames(self):
        src = self.make(self.SPS + self.PPS + self.IDR + self.P1, fps=0.2)
        it = src.frames()
        next(it)
        threading.Timer(0.05, src.close).start()
        t0 = time.monotonic()
        self.assertEqual(list(it), [])
        self.assertLess(time.monotonic() - t0, 1)

    def test_empty_file_is_an_error(self):
        with self.assertRaises(ValueError):
            self.make(b"", fps=30)


class FakeWatcher:
    def __init__(self):
        self.changed = threading.Event()

    def start(self):
        pass

    def stop(self):
        pass

    def join(self, timeout=None):
        pass

    def device(self):
        return 4


class SuperviseReplayTest(unittest.TestCase):
    def test_replay_skips_screen_lookup_and_plays_the_file_at_fixed_fps(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "clip.h264")
        with open(path, "wb") as f:
            f.write(FileSourceTest.SPS + FileSourceTest.PPS + FileSourceTest.IDR)
        calls, logs, stop = [], [], threading.Event()

        def fake_run(open_conn, video_cmd, rect, log, **kw):
            calls.append((video_cmd(40), rect, kw))
            stop.set()
            return "ended"

        boom = AssertionError("回放不该碰显示设置")
        a = argparse.Namespace(ffmpeg="ffmpeg.exe", dump_dir=None, record=False, switch=True, mode="smooth")
        with mock.patch.object(session, "run_session", fake_run), \
                mock.patch.object(usbmux, "DeviceWatcher", FakeWatcher), \
                mock.patch.object(video, "find_output", side_effect=AssertionError("回放不该找屏")) as find_output, \
                mock.patch.object(display, "ensure_mode", side_effect=boom) as ensure_mode, \
                mock.patch.object(display, "find_virtual", side_effect=boom) as find_virtual, \
                mock.patch.object(m, "log", logs.append):
            m.supervise(a, None, None, stop, (path, 2048, 1536, 40))
        for fn in (find_output, ensure_mode, find_virtual):
            fn.assert_not_called()
        cmd, rect, kw = calls[0]
        self.assertEqual((cmd, rect, kw["size"]), (40, (0, 0, 2048, 1536), (2048, 1536)))
        self.assertEqual((kw["fps_top"], kw["adaptive_fps"]), (40, False))
        src = kw["source_factory"](40)
        self.assertIsInstance(src, video.FileSource)
        self.assertEqual(src.fps, 40)
        self.assertIsNone(kw["current_pos"](rect))
        self.assertTrue(any("回放" in l and "2048x1536，40 帧" in l for l in logs), logs)
        self.assertFalse(any("模式 " in l for l in logs))

    def test_parse_size(self):
        self.assertEqual(m.parse_size("2048x1536"), (2048, 1536))
        self.assertEqual(m.parse_size("1280X960"), (1280, 960))
        for bad in ("2048", "x", "0x10", "ax10", "10x-1", ""):
            self.assertIsNone(m.parse_size(bad), bad)


if __name__ == "__main__":
    unittest.main()
