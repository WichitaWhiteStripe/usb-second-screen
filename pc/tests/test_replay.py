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

    def test_first_frame_must_hold_sps_pps_and_idr(self):
        for data in (self.IDR + self.P1, self.SPS + self.IDR, self.PPS + self.IDR, self.SPS + self.PPS + self.P1):
            with self.assertRaises(ValueError, msg=data):
                self.make(data, fps=30)


class FakeTime:
    """假时钟：clock() 每读一次走 0.1 ms；wait(秒) 不真睡，直接把时间拨过去；被叫停返回 True。"""

    def __init__(self):
        self.now, self.waits, self.stopped = 0.0, [], False

    def clock(self):
        self.now += 0.0001
        return self.now

    def wait(self, sec):
        self.waits.append(sec)
        if self.stopped:
            return True
        self.now += max(sec, 0)
        return False


class FileSourcePacingTest(unittest.TestCase):
    def source(self, ft, fps, n_frames, **kw):
        frames = [FileSourceTest.SPS + FileSourceTest.PPS + FileSourceTest.IDR] + [FileSourceTest.P1] * (n_frames - 1)
        return video.FileSource(None, fps, frames=frames, clock=ft.clock, wait=ft.wait, **kw)

    def run_times(self, src, ft, count, lag=None):
        times = []
        for i, _ in enumerate(src.frames()):
            times.append(ft.now)
            if lag and i == lag[0]:
                ft.now += lag[1]
            if len(times) == count:
                src.close()
        return times

    def test_nth_frame_is_due_at_t0_plus_n_over_fps_across_loops(self):
        ft = FakeTime()
        src = self.source(ft, 50, 3)
        t0 = ft.now
        times = self.run_times(src, ft, 8)
        for n, t in enumerate(times):
            self.assertAlmostEqual(t, t0 + n / 50, delta=0.001, msg=f"第 {n} 帧")   # 第 3、6 帧是新一圈的开头

    def test_does_not_wait_when_behind_and_catches_up_without_resetting_t0(self):
        ft = FakeTime()
        src = self.source(ft, 50, 10)
        t0 = ft.now
        times = self.run_times(src, ft, 6, lag=(1, 0.5))   # 第 1 帧之后消费者卡了 0.5 秒（25 帧的量）
        self.assertAlmostEqual(times[1], t0 + 1 / 50, delta=0.001)
        for n in (2, 3, 4, 5):   # 全落后：立刻交出，不再等，也不重置起点
            self.assertAlmostEqual(times[n], times[1] + 0.5, delta=0.003, msg=f"第 {n} 帧不该再等")

    def test_gaps_are_recorded_in_ms(self):
        ft, gaps = FakeTime(), []
        src = self.source(ft, 50, 3, gaps=gaps)
        self.run_times(src, ft, 4)
        self.assertEqual(len(gaps), 3)
        for g in gaps:
            self.assertAlmostEqual(g, 20.0, delta=1.0)

    def test_gap_clock_defaults_to_the_high_resolution_counter(self):
        # 节拍记录和定节拍用同一个时钟，默认是 perf_counter（time.time / 旧版 monotonic 在 Windows 上只有约 15.6 ms 一格）
        self.assertIs(video.FileSource(None, 50, frames=[b"x"])._clock, time.perf_counter)

    def test_windows_timer_resolution_is_raised_and_restored(self):
        for how in ("done", "close", "error"):
            winmm = mock.Mock()
            ft = FakeTime()
            src = self.source(ft, 50, 2, loop=(how != "done"))
            with mock.patch.object(video, "_winmm", return_value=winmm):
                it = src.frames()
                next(it)
                winmm.timeBeginPeriod.assert_called_once_with(1)
                winmm.timeEndPeriod.assert_not_called()
                if how == "done":
                    list(it)
                elif how == "close":
                    src.close()
                    list(it)
                else:
                    with self.assertRaises(RuntimeError):
                        it.throw(RuntimeError("x"))
                winmm.timeEndPeriod.assert_called_once_with(1)

    def test_no_winmm_off_windows(self):
        with mock.patch.object(video.sys, "platform", "linux"):
            self.assertIsNone(video._winmm())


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
        self.assertTrue(any("模式 replay：2048x1536，40 帧" in l for l in logs), logs)
        self.assertFalse(any("虚拟屏" in l for l in logs))

    def test_replay_shares_one_parsed_frame_table_across_epochs(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "clip.h264")
        with open(path, "wb") as f:
            f.write(FileSourceTest.SPS + FileSourceTest.PPS + FileSourceTest.IDR)
        got, stop = [], threading.Event()

        def fake_run(open_conn, video_cmd, rect, log, **kw):
            got.extend([kw["source_factory"](30), kw["source_factory"](30)])
            stop.set()
            return "ended"

        a = argparse.Namespace(ffmpeg="ffmpeg.exe", dump_dir=None, record=False, switch=True, mode="smooth")
        with mock.patch.object(session, "run_session", fake_run), mock.patch.object(usbmux, "DeviceWatcher", FakeWatcher), \
                mock.patch.object(m, "log", lambda s: None), \
                mock.patch.object(video, "load_frames", wraps=video.load_frames) as load:
            m.supervise(a, None, None, stop, (path, 2048, 1536, 30))
        self.assertEqual(load.call_count, 1)
        self.assertIs(got[0]._frames, got[1]._frames)

    def test_replay_command_checks_arguments_before_starting(self):
        ap = argparse.ArgumentParser()
        base = dict(file=None, size="2048x1536", fps=30, minutes=2)
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        junk = os.path.join(d.name, "junk.h264")
        with open(junk, "wb") as f:
            f.write(b"not video")
        for over in ({"file": os.path.join(d.name, "nope.h264")}, {"file": junk}):
            a = argparse.Namespace(**{**base, **over})
            with mock.patch.object(m, "supervise", side_effect=AssertionError("不该起线程")), \
                    self.assertRaises(SystemExit):
                m.replay(a, ap)
        good = os.path.join(d.name, "ok.h264")
        with open(good, "wb") as f:
            f.write(FileSourceTest.SPS + FileSourceTest.PPS + FileSourceTest.IDR)
        for minutes in (0, -1):
            a = argparse.Namespace(**{**base, "file": good, "minutes": minutes})
            with mock.patch.object(m, "supervise", side_effect=AssertionError("不该起线程")), \
                    self.assertRaises(SystemExit):
                m.replay(a, ap)

    def test_parse_size(self):
        self.assertEqual(m.parse_size("2048x1536"), (2048, 1536))
        self.assertEqual(m.parse_size("1280X960"), (1280, 960))
        for bad in ("2048", "x", "0x10", "ax10", "10x-1", ""):
            self.assertIsNone(m.parse_size(bad), bad)


if __name__ == "__main__":
    unittest.main()
