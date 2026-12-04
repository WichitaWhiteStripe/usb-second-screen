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
        self.scale_note = lambda mode, rect: ""   # 不碰真实的 display.scale_percent；要测它的用例换成 m._scale_note 本身
        self.real_scale_note = m._scale_note
        self.display_hint = lambda mode: ""       # 同理不碰真实的 display.find_virtual；要测它的用例换成 m._display_hint 本身
        self.real_display_hint = m._display_hint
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
                    mock.patch.object(m, "log", self.logs.append), \
                    mock.patch.object(m, "_scale_note", self.scale_note), \
                    mock.patch.object(m, "_display_hint", self.display_hint):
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
        self.assertIn("ddagrab=output_idx=1:framerate=30:draw_mouse=0,"
                      "vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio", cmd)
        self.assertEqual(cmd[cmd.index("-bsf:v") + 1], video.COLOR_TAG)       # 默认封装 flv：不再 dump_extra
        self.assertEqual(kw["color"], (1, 0))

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
    def test_native_mode_finds_2048x1536_and_runs_session_at_60(self):
        self.a.mode = "native"
        found = []
        self.go(rect=(1920, 0, 3968, 1536), find={"side_effect": lambda f, w, h: found.append((w, h)) or 1})
        _, kw, cmd, _ = self.calls[0]
        self.assertEqual(found[0], (2048, 1536))
        self.assertEqual((kw["size"], kw["fps_top"], kw["color"]), ((2048, 1536), 60, (1, 0)))
        self.assertTrue(any("模式 native：2048x1536，60 帧，截屏路径 vpp，编码参数 默认，色彩 (1, 0)" in l for l in self.logs),
                        self.logs)

    def test_default_mode_is_smooth_60(self):
        self.go()
        self.assertEqual(self.calls[0][1]["fps_top"], 60)
        self.assertTrue(any("模式 smooth：1600x1200，60 帧" in l for l in self.logs))

    def test_capture_and_enc_args_reach_the_ffmpeg_command(self):
        self.a.capture, self.a.enc_args = "cpu709", "-rc qvbr -qvbr_quality_level 22"
        self.a.container = "h264"
        self.go()
        self.assertEqual(self.calls[0][1]["color"], (1, 0))        # 画面配置里的色彩跟着截屏路径走
        cmd = self.calls[0][2]
        self.assertIn("ddagrab=output_idx=1:framerate=30:draw_mouse=0,hwdownload,format=bgra,"
                      "scale=out_color_matrix=bt709:out_range=limited:threads=4,format=nv12", cmd)
        self.assertIn(video.COLOR_TAG + ",dump_extra", cmd)
        i = cmd.index("h264_amf")
        self.assertEqual(cmd[i + 1:i + 5], ["-rc", "qvbr", "-qvbr_quality_level", "22"])
        self.assertTrue(any("截屏路径 cpu709，编码参数 -rc qvbr -qvbr_quality_level 22，色彩 (1, 0)" in l for l in self.logs))

    def test_container_reaches_the_ffmpeg_command_and_the_mode_line(self):
        self.go()
        self.assertEqual(self.calls[0][2][-3:], ["-f", "flv", "pipe:1"])           # 默认见 video.CONTAINER
        self.assertTrue(any("模式 smooth：" in l and l.endswith("，封装 flv") for l in self.logs), self.logs)
        self.setUp()
        self.a.container = "h264"
        self.go()
        self.assertEqual(self.calls[0][2][-3:], ["-f", "h264", "pipe:1"])
        self.assertTrue(any("模式 smooth：" in l and l.endswith("，封装 h264") for l in self.logs), self.logs)
        self.setUp()
        with mock.patch.object(video, "CONTAINER", "h264"):                          # 模块默认值改了，不带参数也跟着变
            self.go()
        self.assertEqual(self.calls[0][2][-3:], ["-f", "h264", "pipe:1"])

    def test_display_options_go_into_the_control_hello_only_when_given(self):
        self.go()
        self.assertNotIn("hello_extra", self.calls[0][1])                          # 不给：握手不带，iPad 用自己的默认
        self.assertFalse(any("显示方式" in l for l in self.logs))
        self.setUp()
        self.a.display, self.a.queue = "metal", 1
        self.go()
        self.assertEqual(self.calls[0][1]["hello_extra"], {"display": "metal", "queue": 1})
        self.assertTrue(any(l.startswith("显示方式 metal，排队 1") for l in self.logs), self.logs)
        self.setUp()
        self.a.display, self.a.queue = None, 2                                     # 只给一个也行
        self.go()
        self.assertEqual(self.calls[0][1]["hello_extra"], {"queue": 2})
        self.assertTrue(any(l.startswith("显示方式 默认，排队 2") for l in self.logs), self.logs)

    def test_switch_changes_display_mode_then_looks_up_the_new_rect(self):
        self.a.mode, self.a.switch = "native", True
        order = []
        display = types.SimpleNamespace(ensure_mode=lambda w, h, log: order.append(("ensure", w, h)) or True,
                                        ensure_scale=lambda pct, log: order.append(("scale", pct)) or True,
                                        scale_percent=lambda rect: None)
        cursor = types.SimpleNamespace(monitor_rect=lambda w, h: order.append(("rect", w, h)) or (1920, 0, 3968, 1536))
        with mock.patch.dict(sys.modules, {"usbscreen.display": display, "usbscreen.cursor": cursor}), \
                mock.patch.object(usbscreen, "display", display, create=True), \
                mock.patch.object(usbscreen, "cursor", cursor, create=True), \
                mock.patch.object(m, "DISPLAY_SETTLE_S", 0.01):
            self.go(rect=(1920, 0, 3520, 1200), find={"side_effect": lambda f, w, h: order.append(("find", w, h)) or 1})
        # 先切分辨率，再把缩放设成这种模式的值（native 200%），然后才找屏
        self.assertEqual(order[:4], [("ensure", 2048, 1536), ("scale", 200), ("find", 2048, 1536), ("rect", 2048, 1536)])
        self.assertEqual(self.calls[0][3], (1920, 0, 3968, 1536))   # 切了分辨率，传进来的旧矩形不再用

    @staticmethod
    def fake_display(ensure, current=(1600, 1200, 60), scale=None, ensure_scale=lambda pct, log: False):
        return types.SimpleNamespace(ensure_mode=ensure, scale_percent=lambda rect: scale, ensure_scale=ensure_scale,
                                     find_virtual=lambda: ("\\\\.\\DISPLAY9", current, set()))

    # ---- 按模式设缩放（只在本次启动会切分辨率时；假的 display，不碰真实设置）----
    def test_scale_follows_the_mode_even_when_resolution_was_already_right(self):
        cursor = types.SimpleNamespace(monitor_rect=lambda w, h: (1920, 0, 1920 + w, h))
        for mode, want in (("smooth", 150), ("native", 200)):
            self.setUp()
            self.a.mode, self.a.switch = mode, True
            asked = []
            self.go_with_display(self.fake_display(lambda w, h, log: False, current=(1600, 1200, 60),
                                                   ensure_scale=lambda pct, log: asked.append(pct) or True), cursor)
            self.assertEqual(asked, [want])                      # 每次启动只设一次
            w, h = video.MODES[mode].width, video.MODES[mode].height
            self.assertEqual(self.calls[0][3], (1920, 0, 1920 + w, h))   # 缩放变了也重新取桌面矩形

    def test_failed_scale_change_is_one_log_line_and_the_session_still_runs(self):
        self.a.mode, self.a.switch = "native", True

        def refuse(pct, log):
            raise RuntimeError("200% 不在这块屏可选的缩放 [100, 125, 150] 里")

        self.go_with_display(self.fake_display(lambda w, h, log: False, ensure_scale=refuse), rect=(1920, 0, 3968, 1536))
        lines = [l for l in self.logs if "缩放" in l]
        self.assertEqual(len(lines), 1, self.logs)
        self.assertIn("没能把虚拟屏的缩放设成 200%：200% 不在这块屏可选的缩放", lines[0])
        self.assertIn("不影响运行", lines[0])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.calls[0][3], (1920, 0, 3968, 1536))   # 什么都没变，传进来的矩形照用

    def test_scale_is_left_alone_when_the_resolution_switch_failed(self):
        self.a.switch = True
        asked = []

        def ensure(w, h, log):
            raise RuntimeError("虚拟屏是唯一一块屏，自动切分辨率可能让你看不到任何画面，已跳过")

        self.go_with_display(self.fake_display(ensure, ensure_scale=lambda pct, log: asked.append(pct) or True))
        self.assertEqual(asked, [])

    def test_keep_display_never_touches_the_scale(self):
        asked = []
        self.go_with_display(self.fake_display(lambda w, h, log: asked.append("mode") or False,
                                               ensure_scale=lambda pct, log: asked.append(pct) or True))
        self.assertEqual(asked, [])                               # a.switch 没给（等同 --keep-display）

    def go_with_display(self, display, cursor=None, **kw):
        mods = {"usbscreen.display": display}
        if cursor is not None:
            mods["usbscreen.cursor"] = cursor
        with mock.patch.dict(sys.modules, mods), mock.patch.object(usbscreen, "display", display, create=True), \
                mock.patch.object(m, "SCREEN_RETRY_S", 0.05), mock.patch.object(m, "DISPLAY_SETTLE_S", 0.01):
            if cursor is not None:
                with mock.patch.object(usbscreen, "cursor", cursor, create=True):
                    self.go(**kw)
            else:
                self.go(**kw)

    def test_switch_is_attempted_once_per_start_even_if_it_fails(self):
        self.a.switch = True
        attempts = []

        def ensure(w, h, log):
            attempts.append((w, h))
            raise RuntimeError("把虚拟屏切到 1600x1200 失败：试切时 ChangeDisplaySettingsEx 返回 -2。……加 --keep-display 启动")

        # 第一次找屏找不到、要进 10 秒重试：重试那一轮不许再切
        self.go_with_display(self.fake_display(ensure, current=(1280, 720, 60)),
                             find={"side_effect": [RuntimeError("找不到 1600x1200 的虚拟屏"), 1]})
        self.assertEqual(attempts, [(1600, 1200)])
        retry = [l for l in self.logs if l.startswith("找不到 1600x1200 的虚拟屏") and "秒重试" in l]
        self.assertEqual(len(retry), 1, self.logs)
        self.assertTrue(any("本次启动不再尝试切分辨率" in l for l in self.logs), self.logs)
        self.assertEqual(len(self.calls), 1)

    def test_failed_switch_and_no_matching_mode_puts_current_size_and_hint_in_retry_line(self):
        self.a.switch = True

        def ensure(w, h, log):
            raise RuntimeError("切失败")

        self.display_hint = self.real_display_hint
        self.go_with_display(self.fake_display(ensure, current=(1280, 720, 60)),
                             find={"side_effect": [RuntimeError("找不到 1600x1200 的虚拟屏"), 1]})
        retry = next(l for l in self.logs if l.startswith("找不到 1600x1200 的虚拟屏"))
        self.assertTrue(retry.endswith("秒重试（虚拟屏现在是 1280x720，不是 smooth 要的 1600x1200；"
                                       "请在显示设置里把虚拟屏改成 1600x1200）"), retry)

    def test_keep_display_retry_line_also_says_what_the_display_is_now(self):
        self.display_hint = self.real_display_hint                 # a.switch 没给：不切，但重试行照样带当前分辨率
        self.go_with_display(self.fake_display(None, current=(2048, 1536, 60)),
                             find={"side_effect": [RuntimeError("找不到 1600x1200 的虚拟屏"), 1]})
        retry = next(l for l in self.logs if l.startswith("找不到 1600x1200 的虚拟屏"))
        self.assertIn("（虚拟屏现在是 2048x1536，不是 smooth 要的 1600x1200；请在显示设置里把虚拟屏改成 1600x1200）", retry)

    def test_retry_line_has_no_hint_when_the_display_cannot_be_read_or_already_matches(self):
        def no_virtual():
            raise RuntimeError("找不到虚拟屏")

        for find_virtual in (no_virtual, lambda: ("\\\\.\\DISPLAY9", (1600, 1200, 60), set())):
            self.setUp()
            self.display_hint = self.real_display_hint
            display = types.SimpleNamespace(find_virtual=find_virtual)
            self.go_with_display(display, find={"side_effect": [RuntimeError("找不到 1600x1200 的虚拟屏"), 1]})
            retry = next(l for l in self.logs if l.startswith("找不到 1600x1200 的虚拟屏"))
            self.assertTrue(retry.endswith("秒重试"), retry)

    def test_refused_switch_runs_in_the_other_mode_when_display_already_matches_it(self):
        cursor = types.SimpleNamespace(monitor_rect=lambda w, h: (1920, 0, 1920 + w, h))
        for want_mode, cur, other, size, fps in (("smooth", (2048, 1536, 60), "native", (2048, 1536), 60),
                                                 ("native", (1600, 1200, 60), "smooth", (1600, 1200), 60)):
            self.setUp()
            self.a.mode, self.a.switch = want_mode, True
            found = []

            def ensure(w, h, log):
                raise RuntimeError("虚拟屏是唯一一块屏，自动切分辨率可能让你看不到任何画面，已跳过")

            self.go_with_display(self.fake_display(ensure, current=cur), cursor,
                                 find={"side_effect": lambda f, w, h: found.append((w, h)) or 1})
            _, kw, _, rect = self.calls[0]
            self.assertEqual((kw["size"], kw["fps_top"]), (size, fps))
            self.assertEqual(found, [size])
            self.assertEqual(rect, (1920, 0, 1920 + size[0], size[1]))
            want_w = video.MODES[want_mode]
            self.assertTrue(any(f"虚拟屏现在是 {size[0]}x{size[1]}，按 {other} 模式运行（想用 {want_mode} 请在显示设置里把虚拟屏改成 "
                                f"{want_w.width}x{want_w.height}" in l for l in self.logs), self.logs)
            self.assertTrue(any(l.startswith(f"模式 {other}：") for l in self.logs), self.logs)

    def test_scale_is_logged_with_a_hint_when_it_differs_from_the_mode(self):
        self.a.mode = "native"
        for scale, want in ((200, "色彩 (1, 0)，缩放 200%"),
                            (150, "缩放 150%（native 模式建议 200%，在「设置 → 系统 → 屏幕」里改）")):
            self.setUp()
            self.scale_note = self.real_scale_note
            self.a.mode = "native"
            display = types.SimpleNamespace(scale_percent=lambda rect, s=scale: s)
            with mock.patch.dict(sys.modules, {"usbscreen.display": display}), \
                    mock.patch.object(usbscreen, "display", display, create=True):
                self.go(rect=(1920, 0, 3968, 1536))
            line = next(l for l in self.logs if l.startswith("模式 native"))
            self.assertTrue(line.endswith(want + "，封装 flv"), line)   # 封装排在缩放后面

    def test_smooth_scale_note(self):
        for scale, want in ((150, "色彩 (1, 0)，缩放 150%"),
                            (175, "缩放 175%（smooth 模式建议 150%，在「设置 → 系统 → 屏幕」里改）")):
            self.setUp()
            self.scale_note = self.real_scale_note
            display = types.SimpleNamespace(scale_percent=lambda rect, s=scale: s)
            with mock.patch.dict(sys.modules, {"usbscreen.display": display}), \
                    mock.patch.object(usbscreen, "display", display, create=True):
                self.go()
            line = next(l for l in self.logs if l.startswith("模式 smooth"))
            self.assertTrue(line.endswith(want + "，封装 flv"), line)

    def test_without_switch_flag_display_module_is_not_touched(self):
        with mock.patch.dict(sys.modules, {"usbscreen.display": None}):   # 一导入就报错
            self.go()
        self.assertEqual(len(self.calls), 1)


class MeasureLatencyMainTest(unittest.TestCase):
    """measure latency 的入口：display/cursor/measure_ui 全用假的，不切屏、不开窗口。"""

    def run_main(self, ensure, monitor_rect, supervise=None, ensure_scale=lambda pct, log: False):
        logs = []
        display = types.SimpleNamespace(ensure_mode=ensure, scale_percent=lambda rect: None, ensure_scale=ensure_scale)
        cursor = types.SimpleNamespace(monitor_rect=monitor_rect, primary_size=lambda: (1920, 1080))
        ui = types.SimpleNamespace(run_flips=lambda *a, **k: None)
        mods = {"usbscreen.display": display, "usbscreen.cursor": cursor, "usbscreen.measure_ui": ui}
        with mock.patch.dict(sys.modules, mods), mock.patch.object(usbscreen, "display", display, create=True), \
                mock.patch.object(usbscreen, "cursor", cursor, create=True), \
                mock.patch.object(usbscreen, "measure_ui", ui, create=True), \
                mock.patch.object(m, "reconfigure_output"), mock.patch.object(m, "log", logs.append), \
                mock.patch.object(m, "DISPLAY_SETTLE_S", 0), \
                mock.patch.object(m, "supervise", supervise or (lambda *a, **k: None)), \
                contextlib.redirect_stdout(io.StringIO()):
            return m.main(["measure", "latency"]), logs

    def test_supervise_thread_does_not_switch_a_second_time(self):
        seen = []
        ensure_calls = []
        rc, _ = self.run_main(lambda w, h, log: ensure_calls.append((w, h)) or True, lambda w, h: (0, 0, w, h),
                              supervise=lambda a, *r, **k: seen.append(a.switch))
        self.assertEqual(len(ensure_calls), 1)
        self.assertEqual(seen, [False])

    def test_measurement_that_switches_the_display_also_sets_the_scale_once(self):
        asked = []
        self.run_main(lambda w, h, log: False, lambda w, h: (0, 0, w, h),
                      ensure_scale=lambda pct, log: asked.append(pct) or True)
        self.assertEqual(asked, [150])                            # 默认 smooth 模式

    def test_scale_is_not_set_when_the_measurement_could_not_switch(self):
        asked = []

        def ensure(w, h, log):
            raise RuntimeError("虚拟屏是唯一一块屏")

        self.run_main(ensure, lambda w, h: (0, 0, w, h), ensure_scale=lambda pct, log: asked.append(pct) or True)
        self.assertEqual(asked, [])

    def test_no_screen_after_failed_switch_logs_and_returns_nonzero(self):
        def ensure(w, h, log):
            raise RuntimeError("虚拟屏是唯一一块屏")

        def no_rect(w, h):
            raise RuntimeError("找不到 1600x1200 的虚拟屏")

        rc, logs = self.run_main(ensure, no_rect)
        self.assertEqual(rc, 1)
        self.assertTrue(any("找不到 1600x1200 的虚拟屏" in l for l in logs), logs)


class DisplayOptionArgsTest(unittest.TestCase):
    def parse(self, argv):
        seen = []
        with mock.patch.object(m, "reconfigure_output"), mock.patch.object(m, "log", lambda s: None), \
                mock.patch.object(m, "supervise", seen.append), contextlib.redirect_stderr(io.StringIO()):
            m.main(argv)
        return seen[0]

    def test_flags_parse_and_default_to_none(self):
        a = self.parse(["run"])
        self.assertEqual((a.display, a.queue, a.container), (None, None, None))
        a = self.parse(["run", "--display", "timed", "--queue", "2", "--container", "flv"])
        self.assertEqual((a.display, a.queue, a.container), ("timed", 2, "flv"))

    def test_unknown_values_are_usage_errors(self):
        for argv in (["run", "--display", "opengl"], ["run", "--queue", "3"], ["run", "--container", "mkv"]):
            with self.subTest(argv), self.assertRaises(SystemExit):
                self.parse(argv)


class SwitchIntervalTest(unittest.TestCase):
    """解释器线程切换间隔：命令行给了用命令行的，没给用模块默认值，都没有就不动。"""

    def run_main(self, argv):
        logs, seen = [], []
        with mock.patch.object(sys, "setswitchinterval", seen.append), mock.patch.object(m, "reconfigure_output"), \
                mock.patch.object(m, "log", logs.append), mock.patch.object(m, "supervise", lambda a: None), \
                contextlib.redirect_stderr(io.StringIO()):
            m.main(argv)
        return seen, logs

    def test_default_leaves_the_interpreter_alone(self):
        self.assertEqual(self.run_main(["run"]), ([], []))

    def test_command_line_value_is_applied_in_seconds_and_logged(self):
        seen, logs = self.run_main(["run", "--switch-ms", "1"])
        self.assertEqual(seen, [0.001])
        self.assertEqual(logs, ["解释器线程切换间隔 1 ms"])

    def test_module_default_applies_when_the_flag_is_absent_and_the_flag_wins(self):
        with mock.patch.object(m, "SWITCH_MS", 0.5):
            self.assertEqual(self.run_main(["run"])[0], [0.0005])
            self.assertEqual(self.run_main(["run", "--switch-ms", "2"])[0], [0.002])

    def test_out_of_range_is_a_usage_error(self):
        for bad in ("0", "0.05", "101"):
            with self.subTest(bad), self.assertRaises(SystemExit):
                self.run_main(["run", "--switch-ms", bad])

    def test_summarize_does_not_touch_it(self):
        seen = []
        with mock.patch.object(sys, "setswitchinterval", seen.append), mock.patch.object(m, "reconfigure_output"), \
                mock.patch.object(m, "SWITCH_MS", 1), mock.patch("builtins.open", mock.mock_open(read_data="")), \
                contextlib.redirect_stdout(io.StringIO()):
            m.main(["summarize", "x.log"])
        self.assertEqual(seen, [])


class LogFormatTest(unittest.TestCase):
    def test_log_line_has_millisecond_timestamp(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            m.log("你好")
        self.assertRegex(out.getvalue(), r"^\d\d:\d\d:\d\d\.\d{3} 你好\n$")


if __name__ == "__main__":
    unittest.main()
