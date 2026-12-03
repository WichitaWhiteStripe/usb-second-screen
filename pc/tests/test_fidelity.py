import threading
import unittest

from usbscreen import fidelity, measure_ui, protocol as p, quality

W, H = 640, 480


class FakeIpad:
    """假的 iPad：手里有一帧「解码结果」（由测试图按某种矩阵和范围转成），收到回传请求就把那一块发回去。"""

    def __init__(self, probe, matrix="bt709", full=False, y_offset=0, fmt=p.READBACK_NV12_VIDEO, answer=True):
        _, _, self.bgra = quality.ppm_to_bgra(measure_ui.chart_ppm(W, H))
        self.probe, self.fmt, self.answer = probe, fmt, answer
        self.y = bytes(min(255, v + y_offset) for v in quality.luma_plane(self.bgra, matrix, full))
        self.bar_ycc = [quality.ycbcr(*rgb, matrix, full) for rgb in measure_ui.BARS]
        self.requests, self.seq = [], 100

    def grab(self, rect):  # 电脑这边抓原图（这里虚拟屏的左上角就是 (0, 0)）
        left, top, right, bottom = rect
        return b"".join(self.bgra[(r * W + left) * 4:(r * W + right) * 4] for r in range(top, bottom))

    def send(self, message):
        mode, rect = p.unpack_measure(message[5:])
        self.requests.append((mode, rect))
        if not self.answer:
            return
        x, y, w, h = rect
        yp = quality.crop(self.y, W, x, y, w, h)
        bar_w, rows = W // 8, []
        for _ in range(h // 2):   # 色度：按所在色条填（只有色条块用得上）
            row = bytearray()
            for cx in range(x, x + w, 2):
                _, cb, cr = self.bar_ycc[min(7, cx // bar_w)]
                row += bytes((cb, cr))
            rows.append(bytes(row))
        self.seq += 1
        self.probe.on_block(1, self.seq, self.fmt, x, y, w, h, yp + b"".join(rows))


class Clock:
    def __init__(self):
        self.t = 0.0

    def sleep(self, s):
        self.t += s

    def now(self):
        return self.t


def make(**kw):
    clock = Clock()
    probe = fidelity.FidelityProbe((W, H), None, sleep=clock.sleep, now=clock.now)
    ipad = FakeIpad(probe, **kw)
    probe.grab = ipad.grab
    probe.attach(ipad.send)
    probe.on_frame(0, 0, 1000)

    def shake(seconds):
        clock.sleep(seconds)
        return clock.now()

    return probe, ipad, clock, shake


class BlocksTest(unittest.TestCase):
    def test_blocks_are_even_inside_the_screen_and_under_the_limit(self):
        for w, h in ((1600, 1200), (2048, 1536), (640, 480)):
            for name, (x, y, bw, bh) in fidelity.blocks(w, h).items():
                with self.subTest(size=(w, h), name=name):
                    self.assertEqual((x % 2, y % 2, bw % 2, bh % 2), (0, 0, 0, 0))
                    self.assertTrue(0 <= x and x + bw <= w and 0 <= y and y + bh <= h)
                    self.assertLessEqual(bw * bh, p.READBACK_MAX_PIXELS)

    def test_pattern_blocks_stay_inside_their_regions(self):
        r = measure_ui.chart_regions(2048, 1536)
        b = fidelity.blocks(2048, 1536)
        for key in ("hlines", "vlines", "checker"):
            x, y, bw, bh = b[key]
            self.assertTrue(r[key][0] <= x and x + bw <= r[key][2] and y + bh <= r[key][3], key)
        self.assertEqual(b["hlines"][2:], (256, 256))
        self.assertEqual(len(fidelity.bar_centers(2048, b["bars"][2])), 8)


class ProbeTest(unittest.TestCase):
    def test_perfect_decode_reports_full_marks_and_the_right_matrix(self):
        probe, ipad, clock, shake = make()
        probe.run((0, 0, W, H), shake)
        self.assertTrue(probe.done)
        r = probe.result
        self.assertTrue(r["source_ok"])
        self.assertEqual([off for off, _ in r["curve"]], list(fidelity.OFFSETS))
        self.assertEqual(r["text_best"], ("bt709", False))
        self.assertEqual(r["text_psnr"][("bt709", False)], 100.0)
        self.assertLess(r["text_psnr"][("bt709", True)], 40)
        self.assertEqual(r["contrast"], {"hlines": 1.0, "vlines": 1.0, "checker": 1.0})
        self.assertEqual(r["bars"][0], (0, "bt709", False))
        text = probe.report()
        self.assertIn("原图自检（抓到的图案区与测试图源图一致）：是", text)
        self.assertIn("停下后 0.5 s：正文亮度 PSNR 100.0 dB（世代 1 seq", text)
        self.assertIn("1 像素线对对比度：横线 1.0，竖线 1.0，棋盘格 1.0", text)
        self.assertIn("色条：最接近 bt709 有限范围，最大偏差 0", text)
        self.assertTrue(text.startswith(f"清晰度带内测量：{W}x{H}，iPad 回传格式 NV12 有限范围"))

    def test_requests_are_timed_after_the_stop_and_ask_for_readback(self):
        probe, ipad, clock, shake = make()
        probe.run((0, 0, W, H), shake)
        self.assertTrue(all(mode == p.MEASURE_READBACK for mode, _ in ipad.requests))
        self.assertEqual(len(ipad.requests), len(fidelity.OFFSETS) + 4)
        self.assertAlmostEqual(clock.t, 2.0 + 1.0 + fidelity.OFFSETS[-1])   # 等稳定 2 秒、晃 1 秒、最后一次在停下后 2 秒

    def test_bt601_stream_is_identified(self):
        probe, ipad, clock, shake = make(matrix="bt601")
        probe.run((0, 0, W, H), shake)
        self.assertEqual(probe.result["bars"][0][1:], ("bt601", False))
        self.assertIn("色条：最接近 bt601 有限范围", probe.report())

    def test_full_range_block_uses_255_as_full_scale(self):
        probe, ipad, clock, shake = make(full=True, fmt=p.READBACK_NV12_FULL)
        probe.run((0, 0, W, H), shake)
        self.assertEqual(probe.result["contrast"]["vlines"], 1.0)
        self.assertEqual(probe.result["text_best"], ("bt709", True))
        self.assertIn("iPad 回传格式 NV12 全范围", probe.report())

    def test_degraded_decode_gives_lower_psnr(self):
        probe, ipad, clock, shake = make(y_offset=3)
        probe.run((0, 0, W, H), shake)
        self.assertAlmostEqual(probe.result["curve"][-1][1], 38.59, places=1)   # 每个像素差 3：10·log10(255²/9)

    def test_no_reply_is_reported_not_hung(self):
        probe, ipad, clock, shake = make(answer=False)
        real_fetch = probe.fetch
        probe.fetch = lambda rect, timeout=0.01: real_fetch(rect, timeout)
        probe.run((0, 0, W, H), shake)
        self.assertTrue(probe.done)
        self.assertIn("停下后 0.1 s：没有收到回传", probe.report())
        self.assertNotIn("contrast", probe.result)

    def test_no_stream_is_reported(self):
        probe = fidelity.FidelityProbe((W, H), None)
        probe.run((0, 0, W, H), None, wait_stream=0.01)
        self.assertTrue(probe.done)
        self.assertIn("等不到画面", probe.report())

    def test_exception_in_measurement_is_reported_and_marks_done(self):
        probe, ipad, clock, shake = make()
        probe.grab = lambda rect: (_ for _ in ()).throw(OSError("BitBlt 失败"))
        probe.run((0, 0, W, H), shake)
        self.assertTrue(probe.done)
        self.assertIn("测量中断：OSError('BitBlt 失败')", probe.report())

    def test_stale_block_for_another_rect_is_skipped(self):
        probe, ipad, clock, shake = make()
        probe.on_block(1, 1, 1, 0, 0, 2, 2, bytes(6))
        b = probe.fetch((16, 16, 32, 32))
        self.assertEqual(b[3], (16, 16, 32, 32))


class ShakerTest(unittest.TestCase):
    def test_idle_shaker_does_nothing(self):
        s, moves = measure_ui.Shaker(), []
        s.step(moves.append, lambda: moves.append("redraw"))
        self.assertEqual(moves, [])

    def test_shake_moves_then_returns_to_origin_redraws_and_reports_the_time(self):
        clock = Clock()
        s, moves = measure_ui.Shaker(now=clock.now), []
        started, out = threading.Event(), []

        def sleeper(seconds):          # 「晃」的这段时间里窗口线程走 5 个节拍
            for _ in range(5):
                s.step(moves.append, lambda: moves.append("redraw"))
            clock.t = 7.5
            started.set()

        t = threading.Thread(target=lambda: out.append(s.shake(1.0, sleep=sleeper)))
        t.start()
        started.wait(2)
        for _ in range(100):           # 窗口线程继续走节拍，直到发现该停了
            s.step(moves.append, lambda: moves.append("redraw"))
            if "redraw" in moves:
                break
            threading.Event().wait(0.01)
        t.join(2)
        self.assertEqual(moves, [8, 8, 8, -24, 8, -8, "redraw"])
        self.assertEqual((s.offset, out), (0, [7.5]))


if __name__ == "__main__":
    unittest.main()
