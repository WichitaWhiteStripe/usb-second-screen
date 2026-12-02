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


def fake_hook(rect, on_move, stop):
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

        def hook(rect, on_move, stop):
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

        def hook(rect, on_move, stop):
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
