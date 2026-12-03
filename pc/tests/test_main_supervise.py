import argparse
import threading
import time
import unittest
from unittest import mock

from usbscreen import __main__ as m
from usbscreen import session, usbmux, video


class FakeWatcher:
    dev = 4

    def __init__(self):
        self.changed = threading.Event()
        FakeWatcher.last = self

    def start(self):
        self.started = True
        self.stopped = threading.Event()

    def stop(self):
        self.stopped.set()

    def join(self, timeout=None):
        self.joined = True

    def device(self):
        return FakeWatcher.dev


class SuperviseTest(unittest.TestCase):
    def setUp(self):
        FakeWatcher.dev = 4
        self.calls, self.logs, self.stop = [], [], threading.Event()
        self.script = []
        self.a = argparse.Namespace(ffmpeg="ffmpeg.exe", dump_dir=None, record=False)

    def fake_run(self, open_conn, video_cmd, rect, log, **kw):
        self.calls.append((time.monotonic(), kw, video_cmd(30)))
        if len(self.calls) > len(self.script):
            self.stop.set()
            return "ended"
        r = self.script[len(self.calls) - 1]
        if isinstance(r, Exception):
            raise r
        return r

    def go(self, probe=None):
        t = None
        try:
            with mock.patch.object(session, "run_session", self.fake_run), \
                    mock.patch.object(usbmux, "DeviceWatcher", FakeWatcher), \
                    mock.patch.object(video, "find_output", return_value=1), \
                    mock.patch.object(m, "log", self.logs.append):
                t = threading.Thread(target=m.supervise, args=(self.a, (1920, 0, 3520, 1200), probe, self.stop))
                t.start()
                t.join(8)
                self.assertFalse(t.is_alive())
        finally:
            self.stop.set()
            if t is not None:
                t.join(5)
        self.assertTrue(FakeWatcher.last.stopped.is_set())
        self.assertTrue(FakeWatcher.last.joined)

    def gaps(self):
        times = [c[0] for c in self.calls]
        return [b - a for a, b in zip(times, times[1:])]

    def test_session_gets_size_build_tap_and_fps_aware_command(self):
        self.go()
        _, kw, cmd = self.calls[0]
        self.assertEqual(kw["size"], (1600, 1200))
        self.assertEqual(kw["build"], "dev")
        self.assertIsInstance(kw["tap"], video.StreamTap)
        self.assertIn("ddagrab=output_idx=1:framerate=30:draw_mouse=0,hwdownload,format=bgra,format=nv12", cmd)

    def test_old_app_logged_once_per_minute_and_retried_every_second(self):
        self.script = ["old-app", "old-app"]
        self.go()
        self.assertEqual(sum("iPad 上的 App 版本过旧，需要重新安装" in l for l in self.logs), 1)
        self.assertTrue(all(0.9 <= g <= 1.6 for g in self.gaps()), self.gaps())

    def test_ended_session_and_connect_errors_retry_fast(self):
        self.script = ["ended", ConnectionError("usbmux Connect 返回 3"), ConnectionError("usbmux Connect 返回 3")]
        self.go()
        self.assertEqual(len(self.calls), 4)
        self.assertTrue(all(g < 0.5 for g in self.gaps()), self.gaps())
        self.assertEqual(sum("连不上 iPad" in l for l in self.logs), 1)   # 状态不变不重复记

    def test_waits_for_device_then_connects_as_soon_as_it_appears(self):
        FakeWatcher.dev = None

        def plug():
            time.sleep(0.4)
            FakeWatcher.dev = 9
            FakeWatcher.last.changed.set()

        threading.Thread(target=plug, daemon=True).start()
        t0 = time.monotonic()
        self.go()
        self.assertEqual(sum("等待 iPad 接入（USB）" in l for l in self.logs), 1)
        self.assertTrue(any("iPad 已接入（USB，设备号 9）" in l for l in self.logs))
        self.assertLess(self.calls[0][0] - t0, 1.0)

    def test_stop_exits_within_a_second_while_waiting_for_device(self):
        FakeWatcher.dev = None
        t0 = time.monotonic()
        threading.Timer(0.3, self.stop.set).start()
        self.go()
        self.assertLess(time.monotonic() - t0, 1.3)

    def test_old_app_wait_is_interrupted_by_stop(self):
        self.script = ["old-app"] * 50
        t0 = time.monotonic()
        threading.Timer(0.3, self.stop.set).start()
        self.go()
        self.assertLess(time.monotonic() - t0, 1.3)

    def test_returns_when_measurement_is_done(self):
        self.script = ["done", "ended"]
        self.go(probe=object())
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
