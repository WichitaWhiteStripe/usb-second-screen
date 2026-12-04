import threading
import unittest

from usbscreen import fidelity, measure_ui, protocol as p, quality

W, H = 640, 480


class FakeIpad:
    """假的 iPad：手里有一帧「解码结果」（由测试图按某种矩阵和范围转成），收到回传请求就把那一块发回去。"""

    def __init__(self, probe, matrix="bt709", full=False, y_offset=0, fmt=p.READBACK_NV12_VIDEO, answer=True):
        _, _, bgra = quality.ppm_to_bgra(measure_ui.chart_ppm(W, H))
        bgra = bytearray(bgra)
        r = measure_ui.chart_regions(W, H)["text"]     # 正文区真机上是 tk 画的字；这里画非均匀图案，抓错位置就对不上
        for yy in range(r[1], r[3]):
            for xx in range(r[0], r[2]):
                v = (xx * 7 + yy * 13) % 200 + 20
                bgra[(yy * W + xx) * 4:(yy * W + xx) * 4 + 3] = bytes((v, (v + 40) % 256, (v + 90) % 256))
        self.bgra = bytes(bgra)
        self.probe, self.fmt, self.answer = probe, fmt, answer
        self.y = bytes(min(255, v + y_offset) for v in quality.luma_plane(self.bgra, matrix, full))
        self.bar_ycc = [quality.ycbcr(*rgb, matrix, full) for rgb in measure_ui.BARS]
        self.requests, self.seq, self.send_times, self.clock = [], 100, [], None

    def grab(self, rect):  # 电脑这边抓原图（这里虚拟屏的左上角就是 (0, 0)）
        left, top, right, bottom = rect
        return b"".join(self.bgra[(r * W + left) * 4:(r * W + right) * 4] for r in range(top, bottom))

    def send(self, message):
        mode, rect = p.unpack_measure(message[5:])
        self.requests.append((mode, rect))
        self.send_times.append(self.clock.now() if self.clock else None)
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
    ipad.clock = clock
    probe.grab = ipad.grab
    probe.attach(ipad.send)
    probe.on_frame(0, 0, 1000)

    def shake(seconds):
        clock.sleep(seconds)
        return clock.now()

    return probe, ipad, clock, shake


class BlocksTest(unittest.TestCase):
    def test_blocks_are_even_inside_the_screen_and_under_the_limit(self):
        for w, h in ((1600, 1200), (2048, 1536), (640, 480), (1366, 768)):   # 1366 的四分之一是奇数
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
        self.assertIn("停下后 0.5 s（实际 0.50 s）：正文亮度 PSNR 100.0 dB（世代 1 seq", text)
        self.assertIn("1 像素线对对比度：横线 1.0，竖线 1.0，棋盘格 1.0", text)
        self.assertIn("色条：最接近 bt709 有限范围，最大偏差 0", text)
        self.assertTrue(text.startswith(f"清晰度带内测量：{W}x{H}，iPad 回传格式 NV12 有限范围"))

    def test_requests_are_timed_after_the_stop_and_ask_for_readback(self):
        probe, ipad, clock, shake = make()
        probe.run((0, 0, W, H), shake)
        self.assertTrue(all(mode == p.MEASURE_READBACK for mode, _ in ipad.requests))
        self.assertEqual(len(ipad.requests), len(fidelity.OFFSETS) + 4)
        self.assertAlmostEqual(clock.t, 2.0 + 1.0 + fidelity.OFFSETS[-1])   # 等稳定 2 秒、晃 1 秒、最后一次在停下后 2 秒

    def test_slow_computation_does_not_delay_the_timed_requests(self):
        probe, ipad, clock, shake = make()
        real = probe._text_psnr

        def slow(planes, block):
            clock.sleep(0.25)      # 每次算 PSNR 耗 0.25 秒：算在请求循环里的话，后面的请求就全迟了
            return real(planes, block)

        probe._text_psnr = slow
        probe.run((0, 0, W, H), shake)
        t_still = 3.0
        for off, t in zip(fidelity.OFFSETS, ipad.send_times):
            self.assertAlmostEqual(t - t_still, off, delta=0.05)
        self.assertEqual(len(probe.result["actual"]), len(fidelity.OFFSETS))
        self.assertNotIn("超时", probe.report())

    def test_late_request_is_marked_timeout(self):
        probe, ipad, clock, shake = make()
        real = ipad.send
        ipad.send = lambda m: (clock.sleep(0.25), real(m))[1]   # 回传本身慢：请求会迟，要标出来
        probe.attach(ipad.send)
        probe.run((0, 0, W, H), shake)
        self.assertIn("，超时", probe.report())

    def test_frame_leave_time_is_reported_when_known(self):
        probe, ipad, clock, shake = make()
        clock.t = 5.0
        probe.on_frame(7, 123, 10)
        self.assertEqual(probe._leave_ms(7, 4.9), 100)
        self.assertIsNone(probe._leave_ms(8, 4.9))

    def test_unstable_source_is_reported_and_first_grab_is_used(self):
        probe, ipad, clock, shake = make()
        calls = []
        real = ipad.grab

        def grab(rect):
            calls.append(rect)
            data = real(rect)
            return data if len(calls) <= 2 else bytes(len(data))   # 第 1 次自检、第 2 次晃之前正常，之后全黑
        probe.grab = grab
        probe.run((0, 0, W, H), shake)
        self.assertIn("原图不稳定", probe.report())
        self.assertEqual(probe.result["text_psnr"][("bt709", False)], 100.0)

    def test_report_cross_checks_color_sources(self):
        probe, ipad, clock, shake = make()
        probe.color = (1, 0)
        probe.run((0, 0, W, H), shake)
        text = probe.report()
        self.assertIn("画面配置里的色彩 BT.709 有限", text)
        self.assertIn("与四种假设最大值是同一假设", text)
        self.assertIn("一致：正文最佳、色条、配置 都是 bt709 有限", text)
        probe, ipad, clock, shake = make(matrix="bt601")
        probe.color = (1, 0)     # 配置说 709，码流实际 601
        probe.run((0, 0, W, H), shake)
        self.assertIn("不一致：", probe.report())

    def test_ambiguous_bars_are_reported(self):
        probe, ipad, clock, shake = make()
        probe.result["text_best"] = ("bt709", False)
        probe._cross_check({c: 50.0 for c in quality.COMBOS}, ("bt709", False), 2)
        self.assertIn("色条判不出", probe.report())

    def test_failure_makes_ok_false(self):
        probe, ipad, clock, shake = make()
        probe.run((0, 0, W, H), shake)
        self.assertTrue(probe.ok)
        probe, ipad, clock, shake = make(answer=False)
        real_fetch = probe.fetch
        probe.fetch = lambda rect, timeout=0.01: real_fetch(rect, timeout)
        probe.run((0, 0, W, H), shake)
        self.assertFalse(probe.ok)
        probe = fidelity.FidelityProbe((W, H), None)
        probe.run((0, 0, W, H), None, wait_stream=0.01)
        self.assertFalse(probe.ok)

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
    def test_shake_sets_want_before_clearing_still(self):
        s = measure_ui.Shaker(now=lambda: 1.0)
        seen = []
        s._still.clear = lambda: seen.append(s._want.is_set())   # 清「已停」时「要晃」必须已经置上，窗口线程才不会误走停下分支
        s.shake(0, sleep=lambda x: None)
        self.assertEqual(seen, [True])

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
