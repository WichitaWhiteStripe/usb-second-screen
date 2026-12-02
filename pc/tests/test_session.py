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

    def test_cursor_latest_wins(self):
        s = session.Session(self.pc, print)
        s.on_move(0.1, 0.1, True)
        s.on_move(0.5, 0.5, True)
        self.assertEqual(s._pos, (0.5, 0.5, True))


if __name__ == "__main__":
    unittest.main()
