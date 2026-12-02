import sys
import threading
import time
import unittest

from usbscreen.video import VideoSource

SPS = b"\x00\x00\x00\x01\x67\x64"
PPS = b"\x00\x00\x00\x01\x68\xee"
IDR = b"\x00\x00\x00\x01\x65\x88\x80\x01"
P1 = b"\x00\x00\x00\x01\x41\x9a\x01"
P2 = b"\x00\x00\x01\x41\x9b\x00"

_PRE = "import sys;w=sys.stdout.buffer;"
_DATA = f"w.write({SPS + PPS + IDR!r});w.flush();"
_ALL = f"w.write({SPS + PPS + IDR + P1 + P2!r});w.flush();"


def _cmd(script):
    return [sys.executable, "-c", _PRE + script]


class VideoSourceTest(unittest.TestCase):
    def test_crash_reports_returncode_stderr_and_flushed_frames(self):
        s = VideoSource(_cmd(_ALL + "sys.stderr.write('AMF error 18\\n');sys.stderr.flush();sys.exit(3)"))
        frames = list(s.frames())
        self.assertEqual(frames, [SPS + PPS + IDR, P1, P2])
        s._p.wait()
        time.sleep(0.2)
        self.assertEqual(s.returncode, 3)
        self.assertIn("AMF error 18", s.stderr_tail())
        s.close()
        s.close()

    def test_close_from_other_thread_ends_iteration(self):
        s = VideoSource(_cmd(_DATA + "import time;time.sleep(600)"))
        got, err = [], []

        def run():
            try:
                for f in s.frames():
                    got.append(f)
            except BaseException as e:  # noqa
                err.append(e)

        t = threading.Thread(target=run)
        t.start()
        time.sleep(1)
        s.close()
        t.join(2)
        self.assertFalse(t.is_alive())
        self.assertEqual(err, [])
        self.assertIsNotNone(s._p.poll())


if __name__ == "__main__":
    unittest.main()
