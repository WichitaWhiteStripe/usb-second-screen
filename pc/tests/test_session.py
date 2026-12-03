import json
import socket
import sys
import threading
import time
import unittest

from usbscreen import protocol, session

SPS = b"\x00\x00\x00\x01\x67\x64"
PPS = b"\x00\x00\x00\x01\x68\xee"
IDR = b"\x00\x00\x00\x01\x65\x88\x80\x01"
P1 = b"\x00\x00\x00\x01\x41\x9a\x01"
P2 = b"\x00\x00\x01\x41\x9b\x00"
CMD = [sys.executable, "-c",
       f"import sys,time;w=sys.stdout.buffer;w.write({SPS + PPS + IDR + P1 + P2!r});w.flush();time.sleep(600)"]


def fake_hook(rect, on_move, stop, on_delay=None, on_cb_us=None):
    stop.wait()


def read_msgs(sock, want, timeout=5):
    r, out, end = protocol.MessageReader(), [], time.time() + timeout
    while len(out) < want and time.time() < end:
        sock.settimeout(0.5)
        try:
            data = sock.recv(65536)
        except socket.timeout:
            continue
        if not data:
            break
        out += r.feed(data)
    return out


class SessionTest(unittest.TestCase):
    def setUp(self):
        self.pc, self.ipad = socket.socketpair()
        self.logs = []
        self.err = []
        self.t = threading.Thread(target=self.run_it)
        self.t.start()

    def run_it(self):
        try:
            session.run_once(self.pc, CMD, (0, 0, 1600, 1200), self.logs.append, hook=fake_hook)
        except BaseException as e:  # noqa
            self.err.append(e)

    def tearDown(self):
        self.ipad.close()
        self.t.join(5)

    def test_frames_ping_stats_and_prompt_close(self):
        msgs = [m for m in read_msgs(self.ipad, 2) if m[0] == protocol.VIDEO]
        self.assertEqual([p for _, p in msgs], [SPS + PPS + IDR, P1])  # 最后一帧要等下一帧起始才吐
        self.ipad.sendall(protocol.encode(protocol.PING, b"abc"))
        self.ipad.sendall(protocol.encode(protocol.STATS, json.dumps({"fps": 59}).encode()))
        echo = read_msgs(self.ipad, 1)
        self.assertEqual(echo, [(protocol.PING, b"abc")])
        time.sleep(0.3)
        self.assertTrue(any("fps" in l for l in self.logs))
        t0 = time.time()
        self.ipad.close()
        self.t.join(2)
        self.assertFalse(self.t.is_alive())
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(self.err, [])
        self.assertFalse(any("退出码" in l or "returncode" in l for l in self.logs))

    def test_bad_stats_does_not_end_session(self):
        read_msgs(self.ipad, 2)
        self.ipad.sendall(protocol.encode(protocol.STATS, b"{not json"))
        self.ipad.sendall(protocol.encode(protocol.PING, b"x"))
        self.assertEqual(read_msgs(self.ipad, 1), [(protocol.PING, b"x")])
        self.assertTrue(any("STATS" in l for l in self.logs))


class PcStatsTest(unittest.TestCase):
    def test_one_pc_line_per_second_with_bytes_send_ms_and_hook_delay(self):
        a, b = socket.socketpair()
        logs = []
        s = session.Session(a, logs.append)
        s.on_hook_delay(2)
        s.on_hook_delay(4294967000)  # 合成事件的异常时间戳，丢弃
        s.on_hook_cb_us(35)
        s.send_frame(b"x" * 10)
        self.assertEqual(logs, [])  # 不满 1 秒不写
        s._stats_at -= 1.5
        s.send_frame(b"y" * 30)
        self.assertEqual(len(logs), 1)
        self.assertTrue(logs[0].startswith("PC {"))
        d = json.loads(logs[0][3:])
        self.assertEqual(d["bytes"], [10, 30])
        self.assertEqual(d["hook_ms"], [2])
        self.assertEqual(d["hook_cb_us"], [35])
        self.assertEqual(len(d["send_ms"]), 2)
        self.assertEqual(len(read_msgs(b, 2)), 2)
        a.close(); b.close()


class FakeSource:
    returncode = None

    def __init__(self, cmd):
        self.ev = threading.Event()

    def frames(self):
        self.ev.wait()
        return iter(())

    def close(self):
        self.ev.set()

    def stderr_tail(self):
        return ""


class SeqSource:
    """每个实例吐一帧 F<序号>，然后挂起到被 close。"""
    created = []
    gates = {}  # 序号 -> Event：该源要等 Event 置位才吐第一帧
    returncode = None

    def __init__(self, cmd):
        self.n = len(SeqSource.created)
        SeqSource.created.append(self)
        self.ev = threading.Event()

    def frames(self):
        g = SeqSource.gates.get(self.n)
        if g is not None:
            while not g.is_set() and not self.ev.is_set():
                g.wait(0.05)
            if self.ev.is_set():
                return
        yield b"F%d" % self.n
        self.ev.wait()

    def close(self):
        self.ev.set()

    def stderr_tail(self):
        return ""


class KeyframeRequestTest(unittest.TestCase):
    def setUp(self):
        SeqSource.created = []
        SeqSource.gates = {}
        self.pc, self.ipad = socket.socketpair()
        self.logs = []

    def start(self):
        self.t = threading.Thread(target=session.run_once, args=(self.pc, ["x"], None, self.logs.append),
                                  kwargs=dict(hook=fake_hook, source_factory=SeqSource))
        self.t.start()

    def tearDown(self):
        self.ipad.close()
        if hasattr(self, "t"):
            self.t.join(5)

    def frames_until(self, payload, timeout=5):
        end, got = time.time() + timeout, []
        while time.time() < end:
            got += [p for t, p in read_msgs(self.ipad, 1, 0.5) if t == protocol.VIDEO]
            if payload in got:
                break
        return got

    def test_keyframe_constant(self):
        self.assertEqual(protocol.KEYFRAME, 9)

    def test_keyframe_request_restarts_source(self):
        self.start()
        self.assertEqual(self.frames_until(b"F0"), [b"F0"])
        self.ipad.sendall(protocol.encode(protocol.STATS, json.dumps({"last_error": -12909}).encode()))
        self.ipad.sendall(protocol.encode(protocol.KEYFRAME))
        self.assertIn(b"F1", self.frames_until(b"F1"))
        self.assertEqual(len(SeqSource.created), 2)
        self.assertTrue(self.t.is_alive())
        time.sleep(0.2)
        text = "\n".join(self.logs)
        self.assertIn("iPad 请求完整帧，重启编码器", text)
        self.assertIn("-12909", text)
        self.assertNotIn("画面源自行结束", text)

    def test_burst_requests_rate_limited(self):
        self.start()
        self.frames_until(b"F0")
        for _ in range(3):
            self.ipad.sendall(protocol.encode(protocol.KEYFRAME))
            time.sleep(0.1)
        self.assertIn(b"F1", self.frames_until(b"F1"))
        time.sleep(0.3)
        self.assertEqual(len(SeqSource.created), 2)  # 窗口内只立即重启一次
        self.assertIn(b"F2", self.frames_until(b"F2", 4))  # 窗口到期后补一次
        time.sleep(2.5)
        self.assertEqual(len(SeqSource.created), 3)
        self.assertTrue(self.t.is_alive())
        self.assertNotIn("画面源自行结束", "\n".join(self.logs))

    def test_request_before_initial_first_frame_ignored(self):
        gate = SeqSource.gates[0] = threading.Event()
        self.start()
        self.ipad.sendall(protocol.encode(protocol.KEYFRAME))
        time.sleep(0.4)
        self.assertEqual(len(SeqSource.created), 1)
        gate.set()
        self.assertIn(b"F0", self.frames_until(b"F0"))
        time.sleep(0.4)
        self.assertEqual(len(SeqSource.created), 1)

    def test_requests_while_restarted_source_has_no_frame_not_deferred(self):
        gate = SeqSource.gates[1] = threading.Event()
        self.start()
        self.frames_until(b"F0")
        self.ipad.sendall(protocol.encode(protocol.KEYFRAME))
        time.sleep(0.4)
        self.assertEqual(len(SeqSource.created), 2)
        for _ in range(3):
            self.ipad.sendall(protocol.encode(protocol.KEYFRAME))
            time.sleep(0.1)
        time.sleep(2.5)  # 窗口到期也不该有延后重启
        self.assertEqual(len(SeqSource.created), 2)
        gate.set()
        self.assertIn(b"F1", self.frames_until(b"F1"))


class RestartRaceTest(unittest.TestCase):
    def test_end_during_restart_closes_new_source(self):
        a, b = socket.socketpair()
        made, entered, go = [], threading.Event(), threading.Event()

        class Src(FakeSource):
            def __init__(self, cmd):
                super().__init__(cmd)
                self.closed = False
                made.append(self)
                if len(made) == 2:
                    entered.set()
                    go.wait(3)

            def close(self):
                self.closed = True
                super().close()

        s = session.Session(a, print, ["x"], Src)
        s.src = Src(["x"])
        s.awaiting_first = False
        t = threading.Thread(target=s.request_keyframe)
        t.start()
        self.assertTrue(entered.wait(3))
        s.end()
        go.set()
        t.join(3)
        self.assertTrue(made[1].closed)
        a.close(); b.close()


class CursorTest(unittest.TestCase):
    def test_on_move_never_blocks_on_send_lock(self):
        a, b = socket.socketpair()
        s = session.Session(a, print)
        with s.lock:
            t0 = time.time()
            s.on_move(0.1, 0.1, True)
            self.assertLess(time.time() - t0, 0.01)
        a.close(); b.close()

    def test_cursor_messages_sent_last_position_wins(self):
        pc, ipad = socket.socketpair()
        logs = []

        def hook(rect, on_move, stop, on_delay=None, on_cb_us=None):
            on_delay(3)
            on_move(0.1, 0.2, True)
            time.sleep(0.3)
            on_move(0.3, 0.4, True)
            stop.wait()

        t = threading.Thread(target=session.run_once, args=(pc, ["x"], None, logs.append),
                             kwargs=dict(hook=hook, source_factory=FakeSource))
        t.start()
        msgs = read_msgs(ipad, 2)
        ipad.close()
        t.join(3)
        self.assertTrue(msgs and all(m[0] == protocol.CURSOR for m in msgs))
        self.assertEqual(msgs[-1][1], protocol.cursor_payload(0.3, 0.4, True))

    def test_hook_failure_is_logged_and_video_continues(self):
        pc, ipad = socket.socketpair()
        logs = []

        def hook(rect, on_move, stop, on_delay=None, on_cb_us=None):
            raise OSError("安装鼠标钩子失败")

        t = threading.Thread(target=session.run_once, args=(pc, CMD, None, logs.append),
                             kwargs=dict(hook=hook))
        t.start()
        msgs = read_msgs(ipad, 1)
        self.assertEqual(msgs[0][0], protocol.VIDEO)
        ipad.close()
        t.join(3)
        self.assertTrue(any("安装鼠标钩子失败" in l for l in logs))


class FfmpegEarlyExitTest(unittest.TestCase):
    def test_exit_code_and_stderr_logged(self):
        cmd = [sys.executable, "-c",
               f"import sys;w=sys.stdout.buffer;w.write({SPS + PPS + IDR + P1!r});w.flush();"
               "sys.stderr.write('AMF boom\\n');sys.stderr.flush();sys.exit(3)"]
        pc, ipad = socket.socketpair()
        logs = []
        t = threading.Thread(target=session.run_once, args=(pc, cmd, None, logs.append),
                             kwargs=dict(hook=fake_hook))
        t.start()
        t.join(5)
        self.assertFalse(t.is_alive())
        text = "\n".join(logs)
        self.assertIn("returncode=3", text)
        self.assertIn("AMF boom", text)
        ipad.close()


if __name__ == "__main__":
    unittest.main()
