import argparse
import contextlib
import io
import os
import socket
import sys
import threading
import time
import types
import unittest
from unittest import mock

import usbscreen
from usbscreen import __main__ as m
from usbscreen import backpressure, session, usbmux, video


class FakeWatcher:
    dev = 4
    last = None

    def __init__(self):
        self.changed = threading.Event()
        self.stopped = threading.Event()
        self.joined = False
        FakeWatcher.last = self

    def start(self):
        pass

    def stop(self):
        self.stopped.set()

    def join(self, timeout=None):
        self.joined = True

    def device(self):
        return FakeWatcher.dev


class SuperviseTest(unittest.TestCase):
    def setUp(self):
        FakeWatcher.dev, FakeWatcher.last = 4, None
        self.calls, self.logs, self.stop = [], [], threading.Event()
        self.script, self.delays, self.recv_ended, self.session_msgs = [], [], [], []
        self.a = argparse.Namespace(ffmpeg="ffmpeg.exe", dump_dir=None, record=False)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("USBSCREEN_BUILD", None)

    def fake_run(self, open_conn, video_cmd, rect, log, **kw):
        self.calls.append((time.monotonic(), kw, video_cmd(30), rect))
        if len(self.calls) > len(self.script):
            self.stop.set()
            return "ended"
        for msg in self.session_msgs:
            log(msg)
        r = self.script[len(self.calls) - 1]
        if isinstance(r, Exception):
            raise r
        if isinstance(r, float):  # 会话撑这么久再结束
            time.sleep(r)
            return "ended"
        return r

    def blocking_run(self, open_conn, video_cmd, rect, log, **kw):
        """开一条连接（socketpair）并一直读，直到它被关掉。"""
        self.calls.append((time.monotonic(), kw, video_cmd(30), rect))
        c = open_conn()
        try:
            self.recv_ended.append(c.recv(1) == b"")
        except OSError:
            self.recv_ended.append(True)
        return "ended"

    def fake_connect(self, dev, port):
        a, b = socket.socketpair()
        self.addCleanup(b.close)
        return a

    def recording_delay(self, elapsed):
        self.delays.append(elapsed)
        return 0.01

    def go(self, probe=None, rect=(1920, 0, 3520, 1200), run=None, find=None, fast=True):
        t = None
        try:
            with mock.patch.object(session, "run_session", run or self.fake_run), \
                    mock.patch.object(usbmux, "DeviceWatcher", FakeWatcher), \
                    mock.patch.object(usbmux, "connect", self.fake_connect), \
                    mock.patch.object(video, "find_output", **(find or {"return_value": 1})), \
                    mock.patch.object(backpressure, "retry_delay",
                                      self.recording_delay if fast else backpressure.retry_delay), \
                    mock.patch.object(m, "log", self.logs.append):
                t = threading.Thread(target=m.supervise, args=(self.a, rect, probe, self.stop))
                t.start()
                t.join(8)
                self.assertFalse(t.is_alive())
        finally:
            self.stop.set()
            if t is not None:
                t.join(5)
        if FakeWatcher.last is not None:
            self.assertTrue(FakeWatcher.last.stopped.is_set())
            self.assertTrue(FakeWatcher.last.joined)

    def gaps(self):
        times = [c[0] for c in self.calls]
        return [b - a for a, b in zip(times, times[1:])]

    def assertIncreasing(self, xs):
        self.assertGreaterEqual(len(xs), 3, xs)
        self.assertTrue(all(b > a for a, b in zip(xs, xs[1:])), xs)

    def test_session_gets_size_build_tap_and_fps_aware_command(self):
        self.go()
        _, kw, cmd, _ = self.calls[0]
        self.assertEqual(kw["size"], (1600, 1200))
        self.assertEqual(kw["build"], "dev")
        self.assertIsInstance(kw["tap"], video.StreamTap)
        self.assertIn("ddagrab=output_idx=1:framerate=30:draw_mouse=0,hwdownload,format=bgra,format=nv12", cmd)

    def test_build_comes_from_environment(self):
        os.environ["USBSCREEN_BUILD"] = "v9"
        self.go()
        self.assertEqual(self.calls[0][1]["build"], "v9")

    def test_old_app_logged_once_per_minute_and_retried_every_second(self):
        self.script = ["old-app", "old-app"]
        self.go()
        self.assertEqual(sum("iPad 上的 App 版本过旧，需要重新安装" in l for l in self.logs), 1)
        self.assertTrue(all(0.7 <= g <= 2.5 for g in self.gaps()), self.gaps())

    def test_version_mismatch_retries_every_second_logs_once_and_no_old_app_notice(self):
        self.script = ["version", "version"]
        self.session_msgs = ["协议版本不一致：电脑 2，iPad 1，请更新 iPad App"]
        self.go()
        self.assertEqual(sum("请更新" in l for l in self.logs), 1)
        self.assertFalse(any("版本过旧" in l for l in self.logs))
        self.assertTrue(all(0.7 <= g <= 2.5 for g in self.gaps()), self.gaps())

    def test_ended_session_and_connect_errors_retry_fast(self):
        self.script = ["ended", ConnectionError("usbmux Connect 返回 3"), ConnectionError("usbmux Connect 返回 3")]
        self.go(fast=False)
        self.assertEqual(len(self.calls), 4)
        self.assertTrue(all(g < 0.5 for g in self.gaps()), self.gaps())
        self.assertEqual(sum("连不上 iPad" in l for l in self.logs), 1)   # 状态不变不重复记

    def test_instantly_ending_sessions_back_off(self):
        self.script = ["ended"] * 4
        self.go()
        self.assertIncreasing(self.delays)

    def test_session_exceptions_back_off_and_loop_continues(self):
        self.script = [ValueError("boom")] * 3 + ["ended"]
        self.go()
        self.assertTrue(any("会话异常" in l and "boom" in l for l in self.logs))
        self.assertEqual(len(self.calls), 5)
        self.assertIncreasing(self.delays)

    def test_connect_errors_back_off(self):
        self.script = [ConnectionError("x")] * 4
        self.go()
        self.assertIncreasing(self.delays)

    def test_long_session_resets_backoff(self):
        self.script = ["ended", 2.1]
        self.go()
        self.assertEqual(len(self.delays), 3)
        self.assertLess(self.delays[2], 0.5)   # 撑了 2 秒以上，之后的间隔从头算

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

    def test_stop_exits_promptly_while_waiting_for_device(self):
        FakeWatcher.dev = None
        t0 = time.monotonic()
        threading.Timer(0.3, self.stop.set).start()
        self.go()
        self.assertLess(time.monotonic() - t0, 2.0)

    def test_old_app_wait_is_interrupted_by_stop(self):
        self.script = ["old-app"] * 50
        t0 = time.monotonic()
        threading.Timer(0.3, self.stop.set).start()
        self.go()
        self.assertLess(time.monotonic() - t0, 2.0)

    def test_stop_closes_the_connection_in_use(self):
        threading.Timer(0.4, self.stop.set).start()
        self.go(run=self.blocking_run)
        self.assertEqual(self.recv_ended, [True])
        self.assertEqual(len(self.calls), 1)

    def test_unplug_closes_connection_ends_session_and_goes_back_to_waiting(self):
        def unplug():
            time.sleep(0.4)
            FakeWatcher.dev = None

        threading.Thread(target=unplug, daemon=True).start()
        threading.Timer(1.5, self.stop.set).start()
        self.go(run=self.blocking_run)
        self.assertEqual(self.recv_ended, [True])
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(any("等待 iPad 接入（USB）" in l for l in self.logs))

    def test_no_misleading_connect_error_after_stop(self):
        def run(open_conn, video_cmd, rect, log, **kw):
            self.stop.set()
            raise ConnectionError("已停止")

        self.go(run=run)
        self.assertFalse(any("连不上 iPad" in l for l in self.logs))

    def test_screen_lookup_retries_until_both_find_output_and_monitor_rect_succeed(self):
        cursor = types.SimpleNamespace(monitor_rect=mock.Mock(
            side_effect=[RuntimeError("找不到 1600x1200 的显示器"), (0, 0, 1600, 1200)]))
        with mock.patch.dict(sys.modules, {"usbscreen.cursor": cursor}), \
                mock.patch.object(usbscreen, "cursor", cursor, create=True), \
                mock.patch.object(m, "SCREEN_RETRY_S", 0.05):
            self.go(rect=None, find={"side_effect": [RuntimeError("找不到虚拟屏"), 1, 1]})
        self.assertEqual(self.calls[0][3], (0, 0, 1600, 1200))
        self.assertEqual(sum("重试" in l for l in self.logs), 2)

    def test_returns_when_measurement_is_done(self):
        self.script = ["done", "ended"]
        self.go(probe=object())
        self.assertEqual(len(self.calls), 1)

    # ---- 里程碑 2：两种模式 ----
    def test_native_mode_finds_2048x1536_and_runs_session_at_30(self):
        self.a.mode = "native"
        found = []
        self.go(rect=(1920, 0, 3968, 1536), find={"side_effect": lambda f, w, h: found.append((w, h)) or 1})
        _, kw, cmd, _ = self.calls[0]
        self.assertEqual(found[0], (2048, 1536))
        self.assertEqual((kw["size"], kw["fps_top"], kw["color"]), ((2048, 1536), 30, (0, 0)))
        self.assertTrue(any("模式 native：2048x1536，30 帧，截屏路径 cpu，编码参数 默认" in l for l in self.logs), self.logs)

    def test_default_mode_is_smooth_60(self):
        self.go()
        self.assertEqual(self.calls[0][1]["fps_top"], 60)
        self.assertTrue(any("模式 smooth：1600x1200，60 帧" in l for l in self.logs))

    def test_capture_and_enc_args_reach_the_ffmpeg_command(self):
        self.a.capture, self.a.enc_args = "cpu709", "-rc qvbr -qvbr_quality_level 22"
        self.go()
        self.assertEqual(self.calls[0][1]["color"], (1, 0))        # 画面配置里的色彩跟着截屏路径走
        cmd = self.calls[0][2]
        self.assertIn("ddagrab=output_idx=1:framerate=30:draw_mouse=0,hwdownload,format=bgra,"
                      "scale=out_color_matrix=bt709:out_range=limited,format=nv12", cmd)
        self.assertIn(video.COLOR_TAG + ",dump_extra", cmd)
        i = cmd.index("h264_amf")
        self.assertEqual(cmd[i + 1:i + 5], ["-rc", "qvbr", "-qvbr_quality_level", "22"])
        self.assertTrue(any("截屏路径 cpu709，编码参数 -rc qvbr -qvbr_quality_level 22，色彩 (1, 0)" in l for l in self.logs))

    def test_switch_changes_display_mode_then_looks_up_the_new_rect(self):
        self.a.mode, self.a.switch = "native", True
        order = []
        display = types.SimpleNamespace(ensure_mode=lambda w, h, log: order.append(("ensure", w, h)) or True,
                                        scale_percent=lambda rect: None)
        cursor = types.SimpleNamespace(monitor_rect=lambda w, h: order.append(("rect", w, h)) or (1920, 0, 3968, 1536))
        with mock.patch.dict(sys.modules, {"usbscreen.display": display, "usbscreen.cursor": cursor}), \
                mock.patch.object(usbscreen, "display", display, create=True), \
                mock.patch.object(usbscreen, "cursor", cursor, create=True), \
                mock.patch.object(m, "DISPLAY_SETTLE_S", 0.01):
            self.go(rect=(1920, 0, 3520, 1200), find={"side_effect": lambda f, w, h: order.append(("find", w, h)) or 1})
        self.assertEqual(order[:3], [("ensure", 2048, 1536), ("find", 2048, 1536), ("rect", 2048, 1536)])
        self.assertEqual(self.calls[0][3], (1920, 0, 3968, 1536))   # 切了分辨率，传进来的旧矩形不再用

    def test_switch_is_attempted_once_per_start_even_if_it_fails(self):
        self.a.switch = True
        attempts = []

        def ensure(w, h, log):
            attempts.append((w, h))
            raise RuntimeError("把虚拟屏切到 1600x1200 失败：试切时 ChangeDisplaySettingsEx 返回 -2。……加 --keep-display 启动")

        display = types.SimpleNamespace(ensure_mode=ensure, scale_percent=lambda rect: None)
        with mock.patch.dict(sys.modules, {"usbscreen.display": display}), \
                mock.patch.object(usbscreen, "display", display, create=True), \
                mock.patch.object(m, "SCREEN_RETRY_S", 0.05):
            self.go()
        self.assertEqual(attempts, [(1600, 1200)])                  # 只主动切一次；之后的重试只找屏
        self.assertEqual(sum("重试" in l and "--keep-display" in l for l in self.logs), 1)
        self.assertTrue(any("本次启动不再尝试切分辨率" in l for l in self.logs), self.logs)
        self.assertEqual(len(self.calls), 1)                        # 屏本来就在，第二轮找到了，会话照常开始

    def test_scale_is_logged_with_a_hint_when_it_differs_from_the_mode(self):
        self.a.mode = "native"
        for scale, want in ((200, "色彩 (0, 0)，缩放 200%"),
                            (150, "缩放 150%（native 模式建议 200%，在「设置 → 系统 → 屏幕」里改）")):
            self.setUp()
            self.a.mode = "native"
            display = types.SimpleNamespace(scale_percent=lambda rect, s=scale: s)
            with mock.patch.dict(sys.modules, {"usbscreen.display": display}), \
                    mock.patch.object(usbscreen, "display", display, create=True):
                self.go(rect=(1920, 0, 3968, 1536))
            line = next(l for l in self.logs if l.startswith("模式 native"))
            self.assertTrue(line.endswith(want), line)

    def test_without_switch_flag_display_module_is_not_touched(self):
        with mock.patch.dict(sys.modules, {"usbscreen.display": None}):   # 一导入就报错
            self.go()
        self.assertEqual(len(self.calls), 1)


class LogFormatTest(unittest.TestCase):
    def test_log_line_has_millisecond_timestamp(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            m.log("你好")
        self.assertRegex(out.getvalue(), r"^\d\d:\d\d:\d\d\.\d{3} 你好\n$")


if __name__ == "__main__":
    unittest.main()
