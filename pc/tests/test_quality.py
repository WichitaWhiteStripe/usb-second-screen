import math
import unittest

from usbscreen import quality as q
from usbscreen.measure_ui import BARS


class ConvertTest(unittest.TestCase):
    def test_known_values(self):
        self.assertEqual(q.ycbcr(255, 255, 255), (235, 128, 128))
        self.assertEqual(q.ycbcr(0, 0, 0), (16, 128, 128))
        self.assertEqual(q.ycbcr(255, 0, 0, "bt709", False), (63, 102, 240))
        self.assertEqual(q.ycbcr(255, 0, 0, "bt601", False), (81, 90, 240))
        self.assertEqual(q.ycbcr(255, 0, 0, "bt709", True), (54, 99, 255))
        self.assertEqual(q.ycbcr(0, 0, 255, "bt601", True), (29, 255, 107))

    def test_luma_plane_matches_per_pixel_formula(self):
        px = [(0, 0, 0), (255, 255, 255), (255, 0, 0), (0, 255, 0), (0, 0, 255), (12, 200, 99)]
        bgra = b"".join(bytes((b, g, r, 255)) for r, g, b in px)
        for matrix, full in q.COMBOS:
            with self.subTest(matrix=matrix, full=full):
                want = bytes(q.ycbcr(r, g, b, matrix, full)[0] for r, g, b in px)
                self.assertEqual(q.luma_plane(bgra, matrix, full), want)


class PsnrTest(unittest.TestCase):
    def test_ppm_to_bgra(self):
        w, h, bgra = q.ppm_to_bgra(b"P6\n2 1\n255\n" + bytes([1, 2, 3, 4, 5, 6]))
        self.assertEqual((w, h, bgra), (2, 1, bytes([3, 2, 1, 255, 6, 5, 4, 255])))
        with self.assertRaises(ValueError):
            q.ppm_to_bgra(b"P6\n2 1\n255\n" + bytes(5))

    def test_identical_is_inf_and_off_by_one_is_48_dB(self):
        a = bytes(range(200))
        self.assertEqual(q.psnr(a, a), math.inf)
        self.assertAlmostEqual(q.psnr(a, bytes(v + 1 for v in a)), 48.13, places=2)

    def test_length_mismatch_raises(self):
        with self.assertRaises(ValueError):
            q.psnr(b"abc", b"ab")
        with self.assertRaises(ValueError):
            q.psnr(b"", b"")


class ContrastTest(unittest.TestCase):
    W, H = 8, 6

    def plane(self, f):
        return bytes(f(x, y) for y in range(self.H) for x in range(self.W))

    def test_perfect_patterns_give_one(self):
        rows = self.plane(lambda x, y: 235 if y % 2 else 16)
        cols = self.plane(lambda x, y: 235 if x % 2 else 16)
        chk = self.plane(lambda x, y: 235 if (x + y) % 2 else 16)
        self.assertAlmostEqual(q.line_contrast(rows, self.W, self.H, "rows"), 1.0)
        self.assertAlmostEqual(q.line_contrast(cols, self.W, self.H, "cols"), 1.0)
        self.assertAlmostEqual(q.line_contrast(chk, self.W, self.H, "checker"), 1.0)

    def test_wrong_axis_and_flat_gray_give_zero(self):
        rows = self.plane(lambda x, y: 235 if y % 2 else 16)
        self.assertAlmostEqual(q.line_contrast(rows, self.W, self.H, "cols"), 0.0)
        self.assertAlmostEqual(q.line_contrast(rows, self.W, self.H, "checker"), 0.0)
        self.assertAlmostEqual(q.line_contrast(bytes([126]) * 48, self.W, self.H, "rows"), 0.0)

    def test_half_swing_and_full_range_scale(self):
        cols = self.plane(lambda x, y: 180 if x % 2 else 70)
        self.assertAlmostEqual(q.line_contrast(cols, self.W, self.H, "cols"), 110 / 219)
        self.assertAlmostEqual(q.line_contrast(cols, self.W, self.H, "cols", full=True), 110 / 255)

    def test_odd_size_or_wrong_length_raises(self):
        with self.assertRaises(ValueError):
            q.line_contrast(bytes(15), 5, 3, "rows")
        with self.assertRaises(ValueError):
            q.line_contrast(bytes(10), 4, 4, "rows")


class BarsTest(unittest.TestCase):
    def test_each_combo_is_recognised(self):
        for matrix, full in q.COMBOS:
            with self.subTest(matrix=matrix, full=full):
                samples = [q.ycbcr(*rgb, matrix, full) for rgb in BARS]
                self.assertEqual(q.classify_bars(samples, BARS)[0], (0, matrix, full))

    def test_small_noise_keeps_the_right_answer_and_reports_error(self):
        samples = [tuple(v + 2 for v in q.ycbcr(*rgb, "bt709", False)) for rgb in BARS]
        ranked = q.classify_bars(samples, BARS)
        self.assertEqual(ranked[0], (2, "bt709", False))
        self.assertGreater(ranked[1][0], 10)


class Nv12Test(unittest.TestCase):
    def test_split_crop_and_patch_mean(self):
        w, h = 32, 32
        y = bytes([100]) * (w * h)
        c = bytes([90, 240]) * (w // 2) * (h // 2)
        yp, cp = q.nv12_split(y + c, w, h)
        self.assertEqual((len(yp), len(cp)), (1024, 512))
        self.assertEqual(q.patch_mean(yp, cp, w, 16, 16), (100, 90, 240))
        self.assertEqual(q.crop(bytes(range(16)), 4, 1, 2, 2, 2), bytes([9, 10, 13, 14]))

    def test_bad_sizes_raise(self):
        for data, w, h in ((b"\0" * 5, 2, 2), (b"\0" * 6, 3, 2), (b"\0" * 12, 4, 3)):
            with self.subTest(w=w, h=h), self.assertRaises(ValueError):
                q.nv12_split(data, w, h)


class StatsFileTest(unittest.TestCase):
    LINES = ["n:1 mse_avg:0.00 mse_y:0.00 mse_u:0.00 mse_v:0.00 psnr_avg:inf psnr_y:inf psnr_u:inf psnr_v:inf",
             "n:2 mse_avg:1.20 mse_y:1.50 mse_u:0.60 mse_v:0.60 psnr_avg:47.34 psnr_y:46.37 psnr_u:50.35 psnr_v:50.35",
             "garbage"]

    def test_parse(self):
        self.assertEqual(q.parse_psnr_stats(self.LINES), [100.0, 46.37])

    def test_settle_frames(self):
        v = [30, 30, 33, 37, 41, 39, 42, 45, 45]
        self.assertEqual(q.settle_frames(v, 2), 4)        # 第 2 帧停下，再过 4 帧（第 6 帧）起一直 ≥ 40
        self.assertEqual(q.settle_frames(v, 6), 0)
        self.assertIsNone(q.settle_frames([30, 41, 30], 0))
        self.assertIsNone(q.settle_frames(v, 2, threshold=50))

    def test_segment_stats(self):
        values = [30.0] * 4 + [44.0, 46.0, 48.0, 50.0]
        sizes = [1000] * 4 + [100, 100, 100, 300]
        s = q.segment_stats(values, sizes, 4, [("动", 0, 1), ("静", 1, 2)])
        self.assertEqual(s["动"], {"psnr_mean": 30.0, "psnr_min": 30.0, "bytes_max": 1000, "bytes_p95": 1000, "mbps": 0.03})
        self.assertEqual(s["静"]["psnr_mean"], 47.0)
        self.assertEqual(s["静"]["bytes_max"], 300)
        self.assertIsNone(q.segment_stats([], [], 4, [("空", 0, 1)])["空"]["psnr_mean"])


if __name__ == "__main__":
    unittest.main()
