import sys
import unittest


@unittest.skipUnless(sys.platform == "win32", "cursor 仅 Windows")
class NormalizeTest(unittest.TestCase):
    def setUp(self):
        from usbscreen.cursor import normalize
        self.n = normalize
        self.r = (100, 50, 1700, 1250)

    def test_inside(self):
        self.assertEqual(self.n(900, 650, self.r), (0.5, 0.5, True))

    def test_left_top_inclusive(self):
        self.assertEqual(self.n(100, 50, self.r), (0.0, 0.0, True))

    def test_right_bottom_exclusive(self):
        self.assertFalse(self.n(1700, 600, self.r)[2])
        self.assertFalse(self.n(900, 1250, self.r)[2])
        self.assertTrue(self.n(1699, 1249, self.r)[2])

    def test_outside_negative(self):
        x, y, v = self.n(0, 0, self.r)
        self.assertFalse(v)
        self.assertLess(x, 0)


@unittest.skipUnless(sys.platform == "win32", "cursor 仅 Windows")
class CurrentPosTest(unittest.TestCase):
    def test_returns_none_or_normalized_position(self):
        from usbscreen.cursor import current_pos
        pos = current_pos((0, 0, 1600, 1200))
        if pos is not None:      # 没有交互桌面时系统不给位置
            x, y, visible = pos
            self.assertIsInstance(x, float)
            self.assertIsInstance(y, float)
            self.assertEqual(visible, 0 <= x < 1 and 0 <= y < 1)


@unittest.skipUnless(sys.platform == "win32", "cursor 仅 Windows")
class RunHookStopTest(unittest.TestCase):
    def test_stop_already_set_returns(self):
        import threading
        from usbscreen.cursor import run_hook
        stop = threading.Event()
        stop.set()
        th = threading.Thread(target=run_hook, args=((0, 0, 1600, 1200), lambda *a: None, stop), daemon=True)
        th.start()
        th.join(1)
        self.assertFalse(th.is_alive())


if __name__ == "__main__":
    unittest.main()
