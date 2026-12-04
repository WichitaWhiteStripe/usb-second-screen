import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

from usbscreen import protocol as p
from usbscreen import session, video
from usbscreen.probe import LatencyProbe

SPS = b"\x00\x00\x00\x01\x67\x64\x00\x2a"
PPS = b"\x00\x00\x00\x01\x68\xee\x3c\x80"
IDR = b"\x00\x00\x00\x01\x65\x88\x80\x01"
P1 = b"\x00\x00\x00\x01\x41\x9a\x01"


def fake_hook(rect, on_move, stop, on_delay=None, on_cb_us=None):
    stop.wait()


class FakeSource:
    """假的画面源：先吐一个完整帧，再每 interval 秒吐一个 P 帧，直到被 close。"""
    created = []
    interval = 0.01
    pad = 0          # 每个 P 帧额外垫多少字节
    limit = None     # 吐够这么多帧就自己结束（模拟 ffmpeg 退出）
    returncode = None

    def __init__(self, cmd):
        self.cmd, self.closed, self.ev = cmd, False, threading.Event()
        FakeSource.created.append(self)

    def frames(self):
        yield SPS + PPS + IDR
        n = 1
        while not self.ev.wait(self.interval):
            if self.limit is not None and n >= self.limit:
                self.returncode = 3
                return
            yield P1 + b"\xaa" * self.pad
            n += 1

    def close(self):
        self.closed = True
        self.ev.set()

    def stderr_tail(self):
        return "AMF boom"


class FakeIpad:
    """假的 iPad：监听一个本机端口，每个连接读握手、回握手，按 role 归类。"""

    def __init__(self, say_hello=True, version=2, hello_extra=None):
        self.say_hello, self.version, self.hello_extra = say_hello, version, hello_extra or {}
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.addr = self.srv.getsockname()
        self.cond = threading.Condition()
        self.hellos, self.controls, self.videos = [], [], []   # 后两个是 [(连接, MessageReader)]
        threading.Thread(target=self._accept, daemon=True).start()

    def open_conn(self):
        s = socket.create_connection(self.addr, timeout=3)
        s.settimeout(None)
        return s

    def _accept(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._greet, args=(conn,), daemon=True).start()

    def _greet(self, conn):
        r = p.MessageReader()
        msgs = read(conn, r, 1)
        if not msgs or msgs[0][0] != p.HELLO:
            conn.close()
            return
        hello = p.unpack_hello(msgs[0][1])
        if self.say_hello:
            conn.sendall(p.pack_hello(dict({"protocol": self.version, "role": hello["role"], "build": "t",
                                            "model": "iPad4,1", "os": "12.5.7", "screen": [2048, 1536],
                                            "refresh": 60, "wifi_ip": "", "features": []}, **self.hello_extra)))
        with self.cond:
            self.hellos.append(hello)
            (self.controls if hello["role"] == "control" else self.videos).append((conn, r))
            self.cond.notify_all()

    def wait(self, kind, n, timeout=5):
        """等到第 n 条（从 1 数）控制 / 画面连接出现，返回 (连接, reader)。"""
        lst = self.controls if kind == "control" else self.videos
        with self.cond:
            if not self.cond.wait_for(lambda: len(lst) >= n, timeout):
                raise AssertionError(f"等不到第 {n} 条 {kind} 连接")
            return lst[n - 1]

    def close(self):
        self.srv.close()
        for conn, _ in self.controls + self.videos:
            try:
                conn.close()
            except OSError:
                pass


def read(conn, reader, want, timeout=5.0, only=None):
    """读到凑够 want 条消息（only 给定时只数这些类型）；对端关闭就提前返回。"""
    out, end = [], time.time() + timeout
    while len(out) < want and time.time() < end:
        conn.settimeout(0.2)
        try:
            data = conn.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            break
        if not data:
            break
        out += [m for m in reader.feed(data) if only is None or m[0] in only]
    return out


def closed(conn, timeout=3.0):
    """对端是否在 timeout 内关掉了这条连接。"""
    end = time.time() + timeout
    while time.time() < end:
        conn.settimeout(0.2)
        try:
            if not conn.recv(65536):
                return True
        except socket.timeout:
            continue
        except OSError:
            return True
    return False


class Base(unittest.TestCase):
    ipad_args = {}

    def setUp(self):
        FakeSource.created, FakeSource.interval, FakeSource.pad, FakeSource.limit = [], 0.01, 0, None
        self.ipad = FakeIpad(**self.ipad_args)
        self.logs, self.result, self.cmds = [], [], []
        self.tmp = tempfile.TemporaryDirectory()
        self.tap = video.StreamTap(os.path.join(self.tmp.name, "dumps"))
        self.acking = threading.Event()
        self.t = None

    def video_cmd(self, fps):
        self.cmds.append(fps)
        return ["fake", str(fps)]

    def start(self, **kw):
        def run():
            self.result.append(session.run_session(self.ipad.open_conn, self.video_cmd, (0, 0, 1600, 1200),
                                                   self.logs.append, hook=kw.pop("hook", fake_hook),
                                                   source_factory=FakeSource, tap=self.tap, **kw))
        self.t = threading.Thread(target=run)
        self.t.start()

    def tearDown(self):
        self.acking.set()
        self.ipad.close()
        if self.t is not None:
            self.t.join(5)
            self.assertFalse(self.t.is_alive(), "会话线程没有结束")
        self.assertTrue(all(s.closed for s in FakeSource.created), "有画面源没被关闭")
        self.tmp.cleanup()

    def ack_all(self, n):
        """后台线程：读第 n 条画面连接上的帧，逐帧在控制连接上回报。"""
        ctl, _ = self.ipad.wait("control", 1)
        vconn, vreader = self.ipad.wait("video", n)

        def loop():
            while not self.acking.is_set():
                for mtype, payload in read(vconn, vreader, 1, timeout=0.2, only=(p.VIDEO,)):
                    epoch, seq = p.unpack_frame(payload)[:2]
                    try:
                        ctl.sendall(p.pack(p.ACK, epoch, seq, 1, 2, 3))
                    except OSError:
                        return
        threading.Thread(target=loop, daemon=True).start()

    def log_text(self):
        return "\n".join(self.logs)

    def wait_log(self, text, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            if text in self.log_text():
                return True
            time.sleep(0.02)
        return False


class HandshakeAndStreamTest(Base):
    def test_two_connections_same_session_config_then_numbered_frames(self):
        self.start()
        self.ipad.wait("control", 1)
        vconn, vreader = self.ipad.wait("video", 1)
        ctl_hello, video_hello = self.ipad.hellos[0], self.ipad.hellos[1]
        self.assertEqual((ctl_hello["protocol"], ctl_hello["role"], video_hello["role"]), (2, "control", "video"))
        self.assertEqual(len(ctl_hello["session"]), 16)
        self.assertEqual(video_hello["session"], ctl_hello["session"])
        msgs = read(vconn, vreader, 4)
        self.assertEqual([m[0] for m in msgs[:4]], [p.CONFIG, p.VIDEO, p.VIDEO, p.VIDEO])
        self.assertEqual(p.unpack_config(msgs[0][1]), (1, 1600, 1200, 60, 0, 0, SPS[4:], PPS[4:]))
        f0, f1, f2 = (p.unpack_frame(m[1]) for m in msgs[1:4])
        self.assertEqual((f0[0], f0[1], f0[2], f0[5]), (1, 0, p.FLAG_IDR, [IDR[4:]]))   # 第一帧是完整帧，不带参数集
        self.assertEqual((f1[1], f1[2], f1[5]), (1, 0, [P1[4:]]))
        self.assertEqual(f2[1], 2)
        self.assertGreater(f1[3], 0)                                                    # t_out
        self.assertEqual(self.cmds, [60])

    def test_control_connection_carries_ping_cursor_and_no_video(self):
        def hook(rect, on_move, stop, on_delay=None, on_cb_us=None):
            on_delay(2)
            on_move(0.25, 0.5, True)
            stop.wait()

        self.start(hook=hook)
        ctl, reader = self.ipad.wait("control", 1)
        msgs = read(ctl, reader, 3, timeout=2)
        types = {m[0] for m in msgs}
        self.assertTrue({p.PING, p.CURSOR} <= types, types)
        self.assertNotIn(p.VIDEO, types)
        x, y, visible, t = p.unpack(p.CURSOR, next(m[1] for m in msgs if m[0] == p.CURSOR))
        self.assertEqual((x, y, visible), (0.25, 0.5, 1))

    def test_first_frame_timing_and_pc_stats_lines_logged(self):
        self.start()
        self.ack_all(1)
        self.assertTrue(self.wait_log("连接：首帧显示"))
        self.assertTrue(self.wait_log("世代 1：60 帧，启动到首帧"))
        self.assertTrue(self.wait_log("PC {", timeout=3))
        line = next(l for l in self.logs if l.startswith("PC {"))
        d = json.loads(line[3:])
        self.assertTrue({"bytes", "send_ms", "unacked"} <= set(d), d)

    def test_hello_extra_goes_into_the_control_hello_but_not_the_video_one(self):
        self.start(hello_extra={"display": "metal", "queue": 1})
        self.ipad.wait("control", 1)
        self.ipad.wait("video", 1)
        ctl_hello, video_hello = self.ipad.hellos[0], self.ipad.hellos[1]
        self.assertEqual((ctl_hello["display"], ctl_hello["queue"]), ("metal", 1))
        self.assertNotIn("display", video_hello)
        self.assertNotIn("queue", video_hello)

    def test_active_age_from_hello_is_logged(self):
        self.ipad.hello_extra = {"active_ms": 180}
        self.start()
        self.ack_all(1)
        self.assertTrue(self.wait_log("连接（iPad 回到前台已 180 ms）：首帧显示"))

    def test_stats_logged_and_bad_stats_ignored(self):
        self.start()
        ctl, _ = self.ipad.wait("control", 1)
        ctl.sendall(p.encode(p.STATS, b"{not json") + p.encode(p.STATS, json.dumps({"decode_fps": 59}).encode()))
        self.assertTrue(self.wait_log("iPad {'decode_fps': 59}"))
        self.assertIn("STATS 不是合法 JSON", self.log_text())
        self.assertTrue(self.t.is_alive())


class OldAppTest(Base):
    ipad_args = {"say_hello": False}

    def test_no_hello_within_one_second_returns_old_app(self):
        t0 = time.time()
        self.start()
        self.t.join(3)
        self.assertEqual(self.result, ["old-app"])
        self.assertLess(time.time() - t0, 2.5)
        self.assertEqual(FakeSource.created, [])      # 没建画面连接、没起编码器
        self.assertEqual(len(self.ipad.hellos), 1)


class VersionTest(Base):
    ipad_args = {"version": 3}

    def test_newer_ipad_returns_version_and_no_video(self):
        self.start()
        self.t.join(3)
        self.assertEqual(self.result, ["version"])
        self.assertIn("协议版本不一致：电脑 2，iPad 3，请更新电脑端", self.log_text())
        self.assertEqual(FakeSource.created, [])


class LifecycleTest(Base):
    def test_pause_stops_video_keeps_control_then_resume_restarts_with_new_epoch(self):
        self.start()
        ctl, creader = self.ipad.wait("control", 1)
        v1, r1 = self.ipad.wait("video", 1)
        read(v1, r1, 2)
        ctl.sendall(p.pack(p.PAUSE, p.PAUSE_BACKGROUND))
        self.assertTrue(closed(v1))                               # 画面连接被电脑关掉
        self.assertTrue(self.wait_log("iPad 暂停（原因 1）"))
        end = time.time() + 2                                     # cut 不等画面源关完（后台关），这里等一下
        while time.time() < end and not FakeSource.created[0].closed:
            time.sleep(0.01)
        self.assertTrue(FakeSource.created[0].closed)
        time.sleep(0.5)
        self.assertEqual(len(FakeSource.created), 1)              # 暂停期间不起编码器
        self.assertEqual(len(self.ipad.videos), 1)
        self.assertTrue(self.t.is_alive())
        self.assertTrue(any(m[0] == p.PING for m in read(ctl, creader, 50, timeout=1.5)))   # 心跳继续
        ctl.sendall(p.encode(p.RESUME))
        v2, r2 = self.ipad.wait("video", 2)
        msgs = read(v2, r2, 2)
        self.assertEqual(p.unpack_config(msgs[0][1])[0], 2)       # 世代加一
        self.assertEqual(p.unpack_frame(msgs[1][1])[:3], (2, 0, p.FLAG_IDR))
        ctl.sendall(p.pack(p.ACK, 2, 0, 1, 2, 3))
        self.assertTrue(self.wait_log("恢复：首帧显示"))
        self.assertNotIn("重新对齐", self.log_text())
        self.assertNotIn("画面源自行结束", self.log_text())

    def test_resume_answers_ping_so_cursor_confirmation_is_logged(self):
        self.start()
        ctl, creader = self.ipad.wait("control", 1)
        self.ipad.wait("video", 1)
        ctl.sendall(p.pack(p.PAUSE, 1))
        self.assertTrue(self.wait_log("iPad 暂停"))
        read(ctl, creader, 50, timeout=0.3)                       # 清掉之前的消息
        ctl.sendall(p.encode(p.RESUME))
        end = time.time() + 3
        while time.time() < end and "恢复：光标确认" not in self.log_text():
            for mtype, payload in read(ctl, creader, 1, timeout=0.2, only=(p.PING,)):
                seq, t = p.unpack(p.PING, payload)
                ctl.sendall(p.pack(p.PONG, seq, t, t))
        self.assertIn("恢复：光标确认", self.log_text())

    def test_peer_close_ends_promptly_without_false_ffmpeg_log(self):
        self.start()
        ctl, _ = self.ipad.wait("control", 1)
        self.ipad.wait("video", 1)
        t0 = time.time()
        ctl.close()
        self.t.join(3)
        self.assertFalse(self.t.is_alive())
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(self.result, ["ended"])
        self.assertIn("会话结束：", self.log_text())
        self.assertNotIn("画面源自行结束", self.log_text())

    def test_control_close_ends_session_even_if_encoder_stops_producing_frames(self):
        FakeSource.interval = 1000                                # 吐完首帧就不再出帧，直到被 close
        self.start()
        ctl, _ = self.ipad.wait("control", 1)
        v1, r1 = self.ipad.wait("video", 1)
        self.assertEqual(len(read(v1, r1, 2)), 2)                 # 画面配置 + 首帧
        ctl.close()
        self.t.join(2)
        self.assertFalse(self.t.is_alive(), "编码器不出帧时会话结束不了")
        self.assertIn("会话结束：", self.log_text())
        self.assertNotIn("重新对齐", self.log_text())
        self.assertNotIn("画面源自行结束", self.log_text())

    def test_bye_from_ipad_ends_session_with_reason(self):
        self.start()
        ctl, _ = self.ipad.wait("control", 1)
        ctl.sendall(p.pack_bye(p.BYE_REPLACED, "被新会话顶掉"))
        self.t.join(3)
        self.assertIn("iPad 说再见：reason=2 被新会话顶掉", self.log_text())


class BackpressureTest(Base):
    def test_acked_stream_never_realigns(self):
        self.start()
        self.ack_all(1)
        time.sleep(1.2)
        self.assertEqual(len(self.ipad.videos), 1)
        self.assertNotIn("重新对齐", self.log_text())

    def test_unacked_frames_trigger_realign_with_new_connection_and_epoch(self):
        self.start()
        ctl, _ = self.ipad.wait("control", 1)
        v1, r1 = self.ipad.wait("video", 1)       # 读帧但不回报
        threading.Thread(target=read, args=(v1, r1, 10 ** 6, 3), daemon=True).start()
        v2, r2 = self.ipad.wait("video", 2, timeout=3)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）：未确认帧数"))
        self.assertTrue(FakeSource.created[0].closed)
        msgs = read(v2, r2, 2)
        self.assertEqual(p.unpack_config(msgs[0][1])[0], 2)
        self.assertEqual(p.unpack_frame(msgs[1][1])[:3], (2, 0, p.FLAG_IDR))
        self.assertTrue(self.t.is_alive())        # 控制连接没断
        self.assertNotIn("画面源自行结束", self.log_text())

    def test_blocked_video_connection_triggers_realign(self):
        FakeSource.pad, FakeSource.interval = 256 * 1024, 0.005
        self.start()
        self.ipad.wait("control", 1)
        self.ipad.wait("video", 1)                # 完全不读：系统缓冲很快写满
        self.ipad.wait("video", 2, timeout=5)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）：发送跟不上"))

    def test_video_connection_drop_realigns_but_control_survives(self):
        self.start()
        self.ack_all(1)
        v1, _ = self.ipad.wait("video", 1)
        time.sleep(0.2)
        self.acking.set()
        v1.close()
        self.ipad.wait("video", 2, timeout=3)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）"))
        self.assertTrue(self.t.is_alive())


class KeyframeRequestTest(Base):
    def test_request_for_current_epoch_dumps_stream_and_realigns(self):
        self.start()
        self.ack_all(1)
        ctl, _ = self.ipad.wait("control", 1)
        self.assertTrue(self.wait_log("连接：首帧显示"))
        ctl.sendall(p.pack(p.KEYFRAME, p.KF_DECODE_ERROR, -12909, 1))
        self.ipad.wait("video", 2, timeout=3)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）：iPad 要完整帧（reason=1 code=-12909）"))
        self.assertIn("出错前的码流已存到", self.log_text())
        names = os.listdir(self.tap.directory)
        self.assertTrue(any(n.endswith(".h264") and "-c-12909" in n for n in names), names)

    def test_burst_of_requests_in_one_epoch_dumps_and_realigns_once(self):
        self.start()
        self.ack_all(1)
        ctl, _ = self.ipad.wait("control", 1)
        self.assertTrue(self.wait_log("连接：首帧显示"))
        ctl.sendall(p.pack(p.KEYFRAME, p.KF_DECODE_ERROR, -12909, 1) * 5)
        self.ack_all(2)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）"))
        time.sleep(0.5)
        text = self.log_text()
        self.assertEqual(text.count("iPad 要完整帧：reason="), 1, text)
        self.assertEqual(text.count("出错前的码流已存到"), 1, text)
        self.assertEqual(text.count("忽略重复的完整帧请求：世代 1 已在重启") + text.count("忽略过期的完整帧请求"), 4, text)
        self.assertNotIn("重新对齐（第 2 次）", text)
        names = [n for n in os.listdir(self.tap.directory) if n.endswith(".json")]
        self.assertEqual(len(names), 1, names)

    def test_failed_dump_is_not_announced_but_still_realigns(self):
        self.tap = video.StreamTap(None)                          # dump 一律返回 None
        self.start()
        self.ack_all(1)
        ctl, _ = self.ipad.wait("control", 1)
        self.assertTrue(self.wait_log("连接：首帧显示"))
        ctl.sendall(p.pack(p.KEYFRAME, p.KF_DECODE_ERROR, -12909, 1))
        self.ipad.wait("video", 2, timeout=3)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）：iPad 要完整帧（reason=1 code=-12909）"))
        self.assertNotIn("已存到", self.log_text())

    def test_request_for_old_epoch_is_ignored(self):
        self.start()
        self.ack_all(1)
        ctl, _ = self.ipad.wait("control", 1)
        ctl.sendall(p.pack(p.KEYFRAME, p.KF_NO_FRAMES, 0, 7))
        self.assertTrue(self.wait_log("忽略过期的完整帧请求：世代 7，当前 1"))
        time.sleep(0.3)
        self.assertEqual(len(self.ipad.videos), 1)


class EncoderExitTest(Base):
    def test_exit_is_logged_with_returncode_and_restarted_at_most_once_per_second(self):
        FakeSource.limit = 3
        self.start()
        self.ack_all(1)
        self.assertTrue(self.wait_log("画面源自行结束：returncode=3\nAMF boom"))
        self.ipad.wait("video", 2, timeout=3)
        time.sleep(0.5)
        self.assertLessEqual(len(FakeSource.created), 2)
        self.assertNotIn("重新对齐", self.log_text())


class FpsDownshiftTest(Base):
    def test_serious_thermal_restarts_encoder_at_30(self):
        self.start()
        self.ack_all(1)
        ctl, _ = self.ipad.wait("control", 1)
        ctl.sendall(p.encode(p.STATS, json.dumps({"inflight_max": 1, "thermal": 2}).encode()))
        v2, r2 = self.ipad.wait("video", 2, timeout=3)
        self.assertEqual(p.unpack_config(read(v2, r2, 1)[0][1])[3], 30)
        self.assertEqual(self.cmds, [60, 30])
        self.assertTrue(self.wait_log("重启编码器：iPad 发热状态 2，帧率降到 30"))
        self.assertNotIn("重新对齐", self.log_text())


class CursorAndHookStatsTest(Base):
    def test_cursor_sent_on_connect_without_mouse_move(self):
        self.start(current_pos=lambda rect: (0.25, 0.75, True))      # 钩子是 fake_hook：鼠标一次都没动
        ctl, reader = self.ipad.wait("control", 1)
        msgs = read(ctl, reader, 1, timeout=2, only=(p.CURSOR,))
        self.assertTrue(msgs, "连上后没有收到光标")
        self.assertEqual(p.unpack(p.CURSOR, msgs[0][1])[:3], (0.25, 0.75, 1))

    def test_current_pos_failure_is_logged_and_session_continues(self):
        def boom(rect):
            raise RuntimeError("no desktop")

        self.start(current_pos=boom)
        self.ipad.wait("video", 1)
        self.assertTrue(self.wait_log("取不到当前鼠标位置"))
        self.assertTrue(self.t.is_alive())

    def test_pc_line_keeps_hook_keys_and_drops_bogus_hook_delay(self):
        def hook(rect, on_move, stop, on_delay=None, on_cb_us=None):
            on_delay(2)
            on_delay(4294967000)      # 合成事件的异常时间戳，丢弃
            on_cb_us(35)
            stop.wait()

        self.start(hook=hook)
        self.ack_all(1)
        end, d = time.time() + 4, None
        while time.time() < end and d is None:
            d = next((json.loads(l[3:]) for l in list(self.logs) if l.startswith("PC {") and "hook_ms" in l), None)
            time.sleep(0.05)
        self.assertIsNotNone(d, self.log_text())
        self.assertEqual((d["hook_ms"], d["hook_cb_us"]), ([2], [35]))

    def test_hook_failure_is_logged_and_video_continues(self):
        def hook(rect, on_move, stop, on_delay=None, on_cb_us=None):
            raise OSError("安装鼠标钩子失败")

        self.start(hook=hook)
        vconn, vreader = self.ipad.wait("video", 1)
        self.assertGreaterEqual(len(read(vconn, vreader, 3)), 3)
        self.assertIn("鼠标钩子不可用", self.log_text())


class BoomProbe:
    """第一次 on_frame 就抛错的测量探针。"""
    done = False

    def __init__(self):
        self.calls = 0

    def on_frame(self, seq, t_out, size):
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("probe bug")

    def on_result(self, *args):
        pass


class SenderCrashTest(Base):
    def test_unexpected_error_in_video_sender_is_logged_and_epoch_restarted(self):
        self.start(probe=BoomProbe())
        self.ipad.wait("video", 1)
        self.assertTrue(self.wait_log("画面发送线程出错：RuntimeError('probe bug')"))
        v2, r2 = self.ipad.wait("video", 2, timeout=3)
        self.assertEqual(p.unpack_config(read(v2, r2, 1)[0][1])[0], 2)
        self.assertTrue(self.t.is_alive())
        self.assertNotIn("重新对齐（第 1 次）：画面", self.log_text())   # 程序自己的错不算积压


class SpyPolicy(session.FpsPolicy):
    """记下「一个线程还在里面，另一个线程又进来（或读 fps）」的次数。"""
    owner, overlaps = None, 0

    def _guard(self, fn, *args):
        me = threading.get_ident()
        if self.owner not in (None, me):
            self.overlaps += 1
        prev, self.owner = self.owner, me
        time.sleep(0.001)             # 放掉 GIL，没有锁的话别的线程一定会挤进来
        try:
            return fn(*args)
        finally:
            self.owner = prev

    @property
    def fps(self):
        if self.owner not in (None, threading.get_ident()):
            self.overlaps += 1
        return self._fps

    @fps.setter
    def fps(self, value):
        self._fps = value

    def on_stats(self, *args):
        return self._guard(super().on_stats, *args)

    def on_realign(self, *args):
        return self._guard(super().on_realign, *args)

    def on_second(self, *args):
        return self._guard(super().on_second, *args)


class SlowSource:
    def __init__(self):
        self.entered, self.closed = threading.Event(), False

    def close(self):
        self.entered.set()
        time.sleep(1)                 # 像真的 ffmpeg：kill 之后还要等进程退出
        self.closed = True


class SessionUnitTest(unittest.TestCase):
    """不经 run_session，直接拿 Session 和一条本机连接上的 ControlChannel 测。"""

    def setUp(self):
        self.pc, self.peer = socket.socketpair()
        self.logs = []
        self.ctl = session.control.ControlChannel(self.pc, p.MessageReader(), [], self.logs.append, {},
                                                  session.SecondStats())
        self.s = session.Session(self.ctl, None, None, self.logs.append, session_id="0" * 16)

    def tearDown(self):
        self.ctl.end("测试结束")
        self.peer.close()

    def test_resume_resets_clock_sync(self):
        self.ctl.clock.on_pong(0, 5000, 100)
        self.assertIsNotNone(self.ctl.clock.offset_us)
        self.s.on_pause(p.pack(p.PAUSE, p.PAUSE_BACKGROUND)[5:])
        self.assertTrue(self.s.paused and self.ctl.paused)
        self.s.on_resume(b"")
        self.assertFalse(self.s.paused or self.ctl.paused)
        self.assertIsNone(self.ctl.clock.offset_us)               # 暂停前的对时样本全部作废
        self.assertEqual(self.ctl._rtt_from, self.ctl._ping_seq)  # 恢复时发的这条心跳是第一条计入对时的

    def _ack(self, epoch, seq):
        self.s.on_ack(p.pack(p.ACK, epoch, seq, 1, 2, 3)[5:])

    def test_late_ack_of_old_epoch_does_not_count_as_first_frame_after_resume(self):
        self.s.epoch = 1
        self.s.bp.on_sent(0, session.now_us())
        self.s._t_out[0] = session.now_us()                       # 这一帧在暂停之前就从编码器读出来了
        self.s.on_pause(p.pack(p.PAUSE, p.PAUSE_BACKGROUND)[5:])
        time.sleep(0.002)
        self.s.on_resume(b"")
        self._ack(1, 0)                                           # 新世代还没开始，旧世代的回报迟到了
        self.assertNotIn("恢复：首帧显示", "\n".join(self.logs))
        time.sleep(0.002)
        self.s.epoch, self.s._t_out = 2, {0: session.now_us()}    # 新世代的第一帧
        self.s.bp.reset()
        self.s.bp.on_sent(0, session.now_us())
        self._ack(2, 0)
        self.assertIn("恢复：首帧显示", "\n".join(self.logs))
        self.assertIn("（世代 2 seq 0）", "\n".join(self.logs))

    def test_fps_change_cuts_only_the_epoch_it_was_decided_in(self):
        calls = []
        self.s.cut = lambda kind, text, epoch=None: calls.append((kind, epoch))
        self.s.epoch = 7
        self.s.on_stats(json.dumps({"inflight_max": 1, "thermal": 2}).encode())   # 降到 30
        self.s.fps._thermal, self.s.fps._calm_since = 0, time.monotonic() - 301
        self.s.on_second()                                                        # 升回 60
        self.assertEqual(calls, [(session.REFRESH, 7), (session.REFRESH, 7)])

    def test_fps_policy_only_touched_under_session_lock(self):
        spy = self.s.fps = SpyPolicy()
        errors = []

        def hammer(fn):
            try:
                for i in range(40):
                    fn(i)
            except Exception as e:
                errors.append(e)

        stats = [json.dumps({"inflight_max": 3, "thermal": t}).encode() for t in (0, 2)]
        jobs = [lambda i: self.s.on_stats(stats[i % 2]), lambda i: self.s.on_second(),
                lambda i: self.s._on_realign("测试"), lambda i: self.s.current_fps()]
        threads = [threading.Thread(target=hammer, args=(j,)) for j in jobs for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(20)
        self.assertFalse(any(t.is_alive() for t in threads), "有线程卡住（死锁）")
        self.assertEqual(errors, [])
        self.assertEqual(spy.overlaps, 0)
        self.assertEqual(self.s.realigns, 80)

    def test_cut_from_on_second_does_not_hold_up_cursor(self):
        slow = SlowSource()
        self.s.epoch, self.s._src = 1, slow
        self.s.fps.fps, self.s.fps._calm_since = 30, time.monotonic() - 301   # 下一次 on_second 就升回 60 并叫停世代
        t = threading.Thread(target=self.ctl.run_sender, daemon=True)
        t.start()
        self.assertTrue(slow.entered.wait(2), "on_second 没有触发 cut")
        self.assertEqual(self.s._cut[0], session.REFRESH)
        t0 = time.time()
        self.ctl.on_move(0.5, 0.5, True)
        msgs = read(self.peer, p.MessageReader(), 1, timeout=2, only=(p.CURSOR,))
        elapsed = time.time() - t0
        self.assertTrue(msgs, "光标没有发出")
        self.assertLess(elapsed, 0.2, "关画面源期间光标被卡住")
        self.assertFalse(slow.closed)                              # 光标发出时画面源还没关完
        self.ctl.end("测试结束")
        t.join(2)
        self.assertFalse(t.is_alive())


class ProbeTest(Base):
    def test_measure_command_sent_results_reach_probe_and_session_returns_done(self):
        pr = LatencyProbe(want=1)
        self.start(probe=pr)
        ctl, creader = self.ipad.wait("control", 1)
        v, vr = self.ipad.wait("video", 1)
        got = read(ctl, creader, 2, only=(p.MEASURE, p.PING))
        self.assertIn((p.MEASURE, bytes([p.MEASURE_LUMA])), got)
        seq, t = p.unpack(p.PING, next(m[1] for m in got if m[0] == p.PING))
        ctl.sendall(p.pack(p.PONG, seq, t, t))                      # 对时：两边时钟当作一样
        frames = [p.unpack_frame(m[1]) for m in read(v, vr, 4, only=(p.VIDEO,))]
        epoch, fseq, _, t_out = frames[-1][:4]
        time.sleep(0.2)
        pr.on_flip(t_out - 10_000, True)
        ctl.sendall(p.pack_luma(epoch, fseq, 230, t_out + 2_000, t_out + 15_000, t_out + 30_000))
        self.t.join(4)
        self.assertEqual(self.result, ["done"])
        self.assertEqual(len(pr.samples), 1)
        self.assertEqual(pr.samples[0]["flip_to_out"], 10_000)
        self.assertIn("会话结束：测量完成", self.log_text())


class ModeTest(Base):
    def test_native_mode_config_carries_size_color_and_starts_at_30(self):
        self.start(size=(2048, 1536), fps_top=30, color=(1, 0))
        vconn, vreader = self.ipad.wait("video", 1)
        cfg = p.unpack_config(read(vconn, vreader, 1)[0][1])
        self.assertEqual(cfg[:6], (1, 2048, 1536, 30, 1, 0))
        self.assertEqual(self.cmds, [30])

    def test_serious_thermal_does_not_restart_encoder_in_native_mode(self):
        self.start(size=(2048, 1536), fps_top=30)
        ctl, _ = self.ipad.wait("control", 1)
        self.ack_all(1)                                   # 帧都有回报，不会因积压重来
        ctl.sendall(p.encode(p.STATS, json.dumps({"inflight_max": 4, "thermal": 2}).encode()))
        self.assertTrue(self.wait_log("'thermal': 2"))
        ctl.sendall(p.encode(p.STATS, json.dumps({"inflight_max": 4, "thermal": 3}).encode()))
        self.assertTrue(self.wait_log("'thermal': 3"))
        time.sleep(0.3)
        self.assertEqual(self.cmds, [30])
        self.assertNotIn("重启编码器", self.log_text())
        self.assertEqual(self.log_text().count("已经是 30 帧，不再降帧率"), 1)   # 提醒一次，一分钟内不重复
        self.assertIn("iPad 发热状态 2：已经是 30 帧", self.log_text())

    def test_smooth_mode_does_not_claim_it_is_already_at_30_after_dropping_to_30(self):
        self.start(size=(1600, 1200), fps_top=60)
        ctl, _ = self.ipad.wait("control", 1)
        self.ack_all(1)
        ctl.sendall(p.encode(p.STATS, json.dumps({"inflight_max": 4, "thermal": 2}).encode()))
        self.assertTrue(self.wait_log("帧率降到 30"))
        ctl.sendall(p.encode(p.STATS, json.dumps({"inflight_max": 4, "thermal": 3}).encode()))
        self.assertTrue(self.wait_log("'thermal': 3"))
        time.sleep(0.3)
        self.assertNotIn("不再降帧率", self.log_text())



class BlockProbe:
    """只要回传、不要亮度探测的探针（清晰度测量用的那种）。"""
    luma, done = False, False

    def __init__(self):
        self.blocks, self.send, self.frames = [], None, 0

    def attach(self, send):
        self.send = send

    def on_frame(self, seq, t_out, size):
        self.frames += 1

    def on_result(self, *args):
        raise AssertionError("没开亮度探测，不该有亮度结果")

    def on_block(self, *block):
        self.blocks.append(block)


class ReadbackTest(Base):
    def wait_for(self, cond, timeout=3):
        end = time.time() + timeout
        while time.time() < end and not cond():
            time.sleep(0.01)
        return cond()

    def test_probe_requests_a_block_and_gets_the_reply(self):
        pr = BlockProbe()
        self.start(probe=pr)
        ctl, reader = self.ipad.wait("control", 1)
        self.ack_all(1)
        self.assertTrue(self.wait_for(lambda: pr.send is not None and pr.frames > 0))
        pr.send(p.pack_measure(p.MEASURE_READBACK, (0, 0, 4, 2)))
        msgs = read(ctl, reader, 1, only=(p.MEASURE,))
        self.assertEqual([p.unpack_measure(m[1]) for m in msgs], [(p.MEASURE_READBACK, (0, 0, 4, 2))])  # 之前没发过亮度探测
        ctl.sendall(p.pack_readback(1, 5, p.READBACK_NV12_VIDEO, 0, 0, 4, 2, bytes(range(12))))
        self.assertTrue(self.wait_for(lambda: pr.blocks))
        self.assertEqual(pr.blocks[0], (1, 5, p.READBACK_NV12_VIDEO, 0, 0, 4, 2, bytes(range(12))))

    def test_malformed_block_is_logged_and_session_goes_on(self):
        pr = BlockProbe()
        self.start(probe=pr)
        ctl, _ = self.ipad.wait("control", 1)
        self.ack_all(1)
        ctl.sendall(p.encode(p.MEASURE_RESULT, bytes([2, 0, 1])))
        self.assertTrue(self.wait_log("内容不合法，已忽略"))
        self.assertTrue(self.t.is_alive())
        self.assertEqual(pr.blocks, [])

    def test_block_from_another_epoch_is_dropped(self):
        pr = BlockProbe()
        self.start(probe=pr)
        ctl, _ = self.ipad.wait("control", 1)
        self.ack_all(1)
        ctl.sendall(p.pack_readback(99, 5, p.READBACK_NV12_VIDEO, 0, 0, 4, 2, bytes(12)))
        ctl.sendall(p.pack_readback(1, 6, p.READBACK_NV12_VIDEO, 0, 0, 4, 2, bytes(12)))
        self.assertTrue(self.wait_for(lambda: pr.blocks))
        self.assertEqual([b[1] for b in pr.blocks], [6])

    def test_block_without_a_block_probe_is_dropped(self):
        self.start(probe=LatencyProbe(5))
        ctl, _ = self.ipad.wait("control", 1)
        self.ack_all(1)
        ctl.sendall(p.pack_readback(1, 5, p.READBACK_NV12_VIDEO, 0, 0, 4, 2, bytes(12)))
        ctl.sendall(p.encode(p.STATS, json.dumps({"decode_fps": 59}).encode()))
        self.assertTrue(self.wait_log("iPad {'decode_fps': 59}"))    # 读线程还活着，后面的消息照常处理
        self.assertTrue(self.t.is_alive())


if __name__ == "__main__":
    unittest.main()
