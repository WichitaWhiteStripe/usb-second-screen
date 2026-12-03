import ctypes
import sys
import unittest

from usbscreen import display

MODES = {(1024, 768, 60), (1600, 1200, 60), (2048, 1536, 60), (1920, 1080, 30), (1920, 1080, 60), (800, 600, 30)}


class DecideTest(unittest.TestCase):
    def test_already_there_means_no_change(self):
        self.assertIsNone(display.decide((1600, 1200, 60), MODES, 1600, 1200))

    def test_switch_prefers_60_hz(self):
        self.assertEqual(display.decide((1600, 1200, 60), MODES, 2048, 1536), (2048, 1536, 60))
        self.assertEqual(display.decide((1600, 1200, 60), MODES, 1920, 1080), (1920, 1080, 60))

    def test_falls_back_to_highest_rate_when_no_60(self):
        self.assertEqual(display.decide((1600, 1200, 60), MODES, 800, 600), (800, 600, 30))

    def test_missing_resolution_raises_with_a_hint(self):
        with self.assertRaises(RuntimeError) as c:
            display.decide((1600, 1200, 60), MODES, 1280, 960)
        self.assertIn("1280x960", str(c.exception))


class FakeUser32:
    """假的 user32：两台显示器，第二台是虚拟屏。记下 ChangeDisplaySettingsExW 的调用；真切成功就改当前模式。"""

    def __init__(self, virtual=True, test_result=0, change_result=0, sticks=True):
        self.devices = [["\\\\.\\DISPLAY1", "AMD Radeon (TM) Graphics", 0x5, (1920, 1080, 60), [(1920, 1080, 60)]]]
        if virtual:
            self.devices.append(["\\\\.\\DISPLAY6", "Virtual Display Driver", 0x1, (1600, 1200, 60),
                                 [(1600, 1200, 60), (2048, 1536, 60), (2048, 1536, 60)]])
        self.devices.append(["\\\\.\\DISPLAY9", "Virtual Display Driver", 0x0, (0, 0, 0), []])  # 没接入桌面
        self.test_result, self.change_result, self.sticks, self.changes = test_result, change_result, sticks, []

    @staticmethod
    def _obj(ref):
        return ref._obj

    def EnumDisplayDevicesW(self, _dev, i, ref, _flags):
        if i >= len(self.devices):
            return 0
        dd = self._obj(ref)
        dd.DeviceName, dd.DeviceString, dd.StateFlags = self.devices[i][:3]
        return 1

    def EnumDisplaySettingsW(self, name, j, ref):
        dev = next(d for d in self.devices if d[0] == name)
        dm = self._obj(ref)
        if j == -1:
            dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency = dev[3]
            return 1
        if j >= len(dev[4]):
            return 0
        dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency = dev[4][j]
        return 1

    def ChangeDisplaySettingsExW(self, name, ref, _hwnd, flags, _param):
        dm = self._obj(ref)
        self.changes.append((name, dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency, dm.dmFields, flags))
        if flags == 0x2:                 # CDS_TEST：只问行不行，什么都不改
            return self.test_result
        if self.change_result == 0 and self.sticks:
            next(d for d in self.devices if d[0] == name)[3] = (dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency)
        return self.change_result


VIRT = "\\\\.\\DISPLAY6"
FIELDS = 0x80000 | 0x100000 | 0x400000


class EnsureModeTest(unittest.TestCase):
    def test_list_displays_shows_every_attached_display(self):
        self.assertEqual(display.list_displays(FakeUser32()),
                         [("\\\\.\\DISPLAY1", "AMD Radeon (TM) Graphics", (1920, 1080, 60)),
                          (VIRT, "Virtual Display Driver", (1600, 1200, 60))])

    def test_find_virtual_skips_real_and_detached_displays(self):
        name, current, modes = display.find_virtual(FakeUser32())
        self.assertEqual((name, current), (VIRT, (1600, 1200, 60)))
        self.assertEqual(modes, {(1600, 1200, 60), (2048, 1536, 60)})

    def test_no_virtual_display_raises(self):
        with self.assertRaises(RuntimeError):
            display.find_virtual(FakeUser32(virtual=False))

    def test_same_mode_changes_nothing(self):
        u, logs = FakeUser32(), []
        self.assertFalse(display.ensure_mode(1600, 1200, logs.append, u))
        self.assertEqual((u.changes, logs), ([], []))

    def test_switch_tests_first_then_changes_only_the_virtual_display(self):
        u, logs = FakeUser32(), []
        self.assertTrue(display.ensure_mode(2048, 1536, logs.append, u))
        self.assertEqual(u.changes, [(VIRT, 2048, 1536, 60, FIELDS, 0x2), (VIRT, 2048, 1536, 60, FIELDS, 0x1)])
        self.assertIn("从 1600x1200@60 切到 2048x1536@60", logs[0])
        self.assertIn("改回 1600x1200", logs[0])                      # 日志里写着原分辨率和怎么恢复
        self.assertEqual(display.find_virtual(u)[1], (2048, 1536, 60))

    def test_failed_dry_run_never_touches_the_display(self):
        u = FakeUser32(test_result=-2)
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, lambda m: None, u)
        self.assertEqual([ch[5] for ch in u.changes], [0x2])          # 只试了，没真切
        self.assertIn("-2", str(c.exception))
        self.assertIn("--keep-display", str(c.exception))
        self.assertEqual(display.find_virtual(u)[1], (1600, 1200, 60))

    def test_refused_change_raises(self):
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, lambda m: None, FakeUser32(change_result=-1))
        self.assertIn("切换时 ChangeDisplaySettingsEx 返回 -1", str(c.exception))

    def test_change_that_reports_success_but_did_not_take_effect_raises(self):
        logs = []
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, logs.append, FakeUser32(sticks=False))
        self.assertIn("仍是 1600x1200", str(c.exception))
        self.assertIn("--keep-display", str(c.exception))
        self.assertEqual(logs, [])


@unittest.skipUnless(sys.platform == "win32", "只在 Windows 上：只读枚举，不改任何设置")
class RealEnumerationTest(unittest.TestCase):
    def test_structure_sizes_match_windows(self):  # WSL 上 wchar 是 4 字节，大小不同，所以只在 Windows 上比
        self.assertEqual(ctypes.sizeof(display.DEVMODEW), 220)
        self.assertEqual(ctypes.sizeof(display.DISPLAY_DEVICEW), 840)

    def test_enumeration_runs_and_scale_is_sane(self):
        try:
            name, current, modes = display.find_virtual()
        except RuntimeError:
            self.skipTest("这台机器上没有虚拟屏")
        self.assertIn(current, modes)
        self.assertIn((name, current), [(d[0], d[2]) for d in display.list_displays()])
        self.assertIn(display.scale_percent((0, 0, 1, 1)), (None, 100, 125, 150, 175, 200, 225, 250, 300))


if __name__ == "__main__":
    unittest.main()
