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


if __name__ == "__main__":
    unittest.main()
