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


def _flv_tag(kind, body):
    return bytes([kind]) + len(body).to_bytes(3, "big") + bytes(7) + body + (11 + len(body)).to_bytes(4, "big")


_AVCC = bytes([1, 0x64, 0, 0x32, 0xFF, 0xE1, 0, 2]) + SPS[4:] + bytes([1, 0, 2]) + PPS[4:]
_FLV = (b"FLV\x01\x01" + (9).to_bytes(4, "big") + bytes(4) + _flv_tag(9, b"\x17\x00\x00\x00\x00" + _AVCC)
        + _flv_tag(9, b"\x17\x01\x00\x00\x00" + (4).to_bytes(4, "big") + IDR[4:])
        + _flv_tag(9, b"\x27\x01\x00\x00\x00" + (3).to_bytes(4, "big") + P1[4:]))


class FlvVideoSourceTest(unittest.TestCase):
    """命令以 -f flv <输出> 结尾时，VideoSource 按 FLV 拆帧；交出来的仍是 Annex-B 的一帧。"""

    def _source(self, script):
        return VideoSource(_cmd(script) + ["-f", "flv", "pipe:1"])   # python -c 后面多出来的参数不影响脚本

    def test_flv_output_becomes_annexb_frames_without_waiting_for_the_next_one(self):
        # 写完两帧后进程一直不退出：第二帧后面没有「下一帧」，裸码流的切法会一直等，FLV 立刻交出
        s = self._source(f"w.write({_FLV!r});w.flush();import time;time.sleep(600)")
        got = []

        def run():
            for f in s.frames():
                got.append(f)

        t = threading.Thread(target=run, daemon=True)
        t.start()
        try:
            deadline = time.monotonic() + 5
            while len(got) < 2 and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertEqual(got, [SPS + PPS + IDR, P1])
        finally:
            s.close()                                    # 断言不过也要把子进程收掉，不留一个睡 10 分钟的进程
            t.join(2)
        self.assertFalse(t.is_alive())

    def test_output_that_is_not_flv_ends_the_source_with_a_reason(self):
        s = self._source(_ALL)                           # 写出的是裸码流，命令却说是 FLV
        try:
            self.assertEqual(list(s.frames()), [])
            self.assertIn("不是预期的 FLV", s.stderr_tail())
        finally:
            s.close()

    def test_raw_command_still_uses_the_annexb_splitter(self):
        s = VideoSource(_cmd(_ALL))
        self.assertEqual(list(s.frames()), [SPS + PPS + IDR, P1, P2])
        s.close()


if __name__ == "__main__":
    unittest.main()
