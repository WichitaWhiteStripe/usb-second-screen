import unittest

from usbscreen import measure_ui as ui


class TimerLayoutTest(unittest.TestCase):
    def test_virtual_right_of_primary(self):
        lap, virt = ui.timer_geometries((1920, 0, 3520, 1200), (1920, 1080))
        self.assertEqual(lap, (1280, 40, 640, 260))
        self.assertEqual(virt, (1920, 40, 640, 260))

    def test_virtual_left_of_primary(self):
        lap, virt = ui.timer_geometries((-1600, 0, 0, 1200), (1920, 1080))
        self.assertEqual(lap, (0, 40, 640, 260))
        self.assertEqual(virt, (-640, 40, 640, 260))

    def test_virtual_below_and_above(self):
        lap, virt = ui.timer_geometries((0, 1080, 1600, 2280), (1920, 1080))
        self.assertEqual((lap, virt), ((40, 820, 640, 260), (40, 1080, 640, 260)))
        lap, virt = ui.timer_geometries((0, -1200, 1600, 0), (1920, 1080))
        self.assertEqual((lap, virt), ((40, 0, 640, 260), (40, -260, 640, 260)))

    def test_virtual_is_only_display(self):
        with self.assertRaisesRegex(ValueError, "笔记本屏和虚拟屏"):
            ui.timer_geometries((0, 0, 1920, 1080), (1920, 1080))

    def test_marquee_marks(self):
        self.assertEqual([ui.marquee_mark(i) for i in (0, 1, 9, 10, 20, 59)], [2, 0, 0, 1, 1, 0])

    def test_marquee_advances_one_cell_per_60th_second(self):
        self.assertEqual(ui.marquee_cell(0), 0)
        self.assertEqual(ui.marquee_cell(16), 0)
        self.assertEqual(ui.marquee_cell(17), 1)
        self.assertEqual(ui.marquee_cell(999), 59)
        self.assertEqual(ui.marquee_cell(1000), 0)


class ChartTest(unittest.TestCase):
    W, H = 1600, 1200

    def setUp(self):
        self.ppm = ui.chart_ppm(self.W, self.H)
        self.head = b"P6\n1600 1200\n255\n"

    def px(self, x, y):
        o = len(self.head) + 3 * (y * self.W + x)
        return tuple(self.ppm[o:o + 3])

    def test_header_and_size(self):
        self.assertTrue(self.ppm.startswith(self.head))
        self.assertEqual(len(self.ppm), len(self.head) + self.W * self.H * 3)

    def test_one_pixel_line_pairs_and_checker(self):
        k, wht = (0, 0, 0), (255, 255, 255)
        self.assertEqual([self.px(5, y) for y in range(4)], [k, wht, k, wht])          # 横线对
        self.assertEqual([self.px(6, y) for y in range(2)], [k, wht])
        self.assertEqual([self.px(400 + x, 7) for x in range(4)], [k, wht, k, wht])    # 竖线对
        self.assertEqual([self.px(800 + x, 0) for x in range(3)], [k, wht, k])         # 棋盘格
        self.assertEqual([self.px(800 + x, 1) for x in range(3)], [wht, k, wht])
        self.assertEqual(self.px(1300, 10), wht)

    def test_text_area_blank_and_color_bars(self):
        self.assertEqual(self.px(10, 300), (255, 255, 255))
        self.assertEqual(self.px(10, 1049), (255, 255, 255))
        self.assertEqual([self.px(100 + 200 * i, 1100) for i in range(8)], ui.BARS)

    def test_gray_ramp_below_the_bars(self):
        self.assertEqual(ui.GRAYS, [32, 64, 96, 128, 160, 192, 224])
        gw = self.W // 7                                    # 228
        self.assertEqual([self.px(gw * i + gw // 2, 1175)[0] for i in range(7)], ui.GRAYS)
        self.assertEqual(self.px(gw // 2, 1150), (32, 32, 32))      # 灰阶行的第一行
        self.assertEqual(self.px(100, 1149), (255, 255, 255))       # 上一行还是色条（白）
        self.assertEqual(self.px(1599, 1199), (224, 224, 224))      # 右边除不尽的几列补最后一级

    def test_regions_and_text_px(self):
        r = ui.chart_regions(self.W, self.H)
        self.assertEqual(r["text"], (0, 300, 1600, 1050))
        self.assertEqual(r["bars"], (0, 1050, 1600, 1150))
        self.assertEqual(r["grays"], (0, 1150, 1600, 1200))
        self.assertEqual(ui.text_px(9, 150), 18)
        self.assertEqual(ui.text_px(12, 200), 32)


if __name__ == "__main__":
    unittest.main()
