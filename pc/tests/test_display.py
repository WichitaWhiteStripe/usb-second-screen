import ctypes
import sys
import unittest
from unittest import mock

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

    def __init__(self, virtual=True, test_result=0, change_result=0, sticks=True, real=True, unreadable=()):
        self.devices = [["\\\\.\\DISPLAY1", "AMD Radeon (TM) Graphics", 0x5 if real else 0x4, (1920, 1080, 60),
                         [(1920, 1080, 60)]]]
        self.unreadable = set(unreadable)  # 这些设备读不到当前模式
        if virtual:
            self.devices.append(["\\\\.\\DISPLAY6", "Virtual Display Driver", 0x1, (1600, 1200, 60),
                                 [(1600, 1200, 60), (2048, 1536, 60), (2048, 1536, 60)]])
        self.devices.append(["\\\\.\\DISPLAY9", "Virtual Display Driver", 0x0, (0, 0, 0), []])  # 没接入桌面
        self.test_result, self.change_result, self.sticks, self.changes = test_result, change_result, sticks, []
        # 缩放（DisplayConfig 那一套接口）：每块屏 [最小偏移, 当前偏移, 最大偏移]，相对各自的推荐档位。
        # 内屏推荐 150%、可选 100～175%、现在 150%；虚拟屏推荐 100%、可选 100～250%、现在 150%
        self.scales = {"\\\\.\\DISPLAY1": [-2, 0, 1], "\\\\.\\DISPLAY6": [0, 2, 6], "\\\\.\\DISPLAY9": [0, 0, 6]}
        self.query_result = self.get_result = self.set_result = 0
        self.scale_sticks, self.scale_sets, self.scale_reads = True, [], []

    ADAPTER = 0x1234

    def _active(self):
        return [d[0] for d in self.devices if d[2] & 0x1]

    def GetDisplayConfigBufferSizes(self, flags, n_paths, n_modes):
        assert flags == 2                # QDC_ONLY_ACTIVE_PATHS
        self._obj(n_paths).value, self._obj(n_modes).value = len(self._active()), 2 * len(self._active())
        return self.query_result

    def QueryDisplayConfig(self, flags, n_paths, paths, n_modes, modes, _topology):
        assert flags == 2 and len(paths) == len(self._active()) and len(modes) == 2 * len(self._active())
        for i in range(len(paths)):
            paths[i].sourceInfo.adapterId.LowPart, paths[i].sourceInfo.id = self.ADAPTER, i
        return self.query_result

    def _packet(self, ref, kind):
        pkt = self._obj(ref)
        assert pkt.header.size == ctypes.sizeof(pkt) and pkt.header.adapterId.LowPart == self.ADAPTER
        assert isinstance(pkt, kind), type(pkt)
        return pkt, self._active()[pkt.header.id]

    def DisplayConfigGetDeviceInfo(self, ref):
        if self._obj(ref).header.type == 1:                 # 取这条路径的 GDI 设备名
            pkt, name = self._packet(ref, display._SourceName)
            pkt.viewGdiDeviceName = name
            return 0
        assert self._obj(ref).header.type == -3             # 读缩放
        pkt, name = self._packet(ref, display._ScaleGet)
        self.scale_reads.append(name)
        pkt.minRel, pkt.curRel, pkt.maxRel = self.scales[name]
        return self.get_result

    def DisplayConfigSetDeviceInfo(self, ref):
        assert self._obj(ref).header.type == -4             # 设缩放
        pkt, name = self._packet(ref, display._ScaleSet)
        self.scale_sets.append((name, pkt.rel))
        if self.set_result == 0 and self.scale_sticks:
            self.scales[name][1] = pkt.rel
        return self.set_result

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
            if name in self.unreadable:
                return 0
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


REAL = "\\\\.\\DISPLAY1"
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
        with self.assertRaises(RuntimeError) as c:
            display.find_virtual(FakeUser32(virtual=False))
        self.assertNotIn("--keep-display", str(c.exception))          # 找不到屏不是「切换失败」，不带这条提示

    def test_display_whose_mode_cannot_be_read_is_listed_as_zero(self):
        u = FakeUser32(unreadable=[REAL])
        self.assertEqual(display.list_displays(u), [(REAL, "AMD Radeon (TM) Graphics", (0, 0, 0)),
                                                    (VIRT, "Virtual Display Driver", (1600, 1200, 60))])
        self.assertEqual(display.find_virtual(u)[:2], (VIRT, (1600, 1200, 60)))   # 别的屏读不到不耽误找虚拟屏

    def test_two_virtual_displays_raise_and_name_both(self):
        u = FakeUser32()
        u.devices[2][2] = 0x1                                          # 第二块虚拟屏也接入了桌面
        u.devices[2][3] = (1024, 768, 60)
        with self.assertRaises(RuntimeError) as c:
            display.find_virtual(u)
        self.assertIn(VIRT, str(c.exception))
        self.assertIn("\\\\.\\DISPLAY9", str(c.exception))
        with self.assertRaises(RuntimeError):
            display.ensure_mode(2048, 1536, lambda m: None, u)
        self.assertEqual(u.changes, [])

    def test_virtual_display_as_the_only_display_is_never_switched(self):
        u, logs = FakeUser32(real=False), []
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, logs.append, u)
        self.assertEqual(len(u.changes), 0)                            # 连试切都没做
        self.assertIn("虚拟屏是唯一一块屏", str(c.exception))
        self.assertIn("--keep-display", str(c.exception))
        self.assertEqual((logs, display.find_virtual(u)[1]), ([], (1600, 1200, 60)))

    def test_other_display_without_a_readable_mode_does_not_count(self):
        u = FakeUser32(unreadable=[REAL])                              # 另一块屏当前模式读成 (0, 0, 0)：不算可用
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, lambda m: None, u)
        self.assertEqual(len(u.changes), 0)
        self.assertIn("虚拟屏是唯一一块屏", str(c.exception))

    def test_mirroring_driver_does_not_count_as_another_display(self):
        u = FakeUser32()
        u.devices[0][2] = 0x1 | 0x8                                    # 另一块是镜像驱动（远程控制软件装的那种），不是真屏
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, lambda m: None, u)
        self.assertEqual(len(u.changes), 0)
        self.assertIn("虚拟屏是唯一一块屏", str(c.exception))
        self.assertEqual(len(display.list_displays(u)), 2)             # 列表里照样列出来

    def test_only_display_already_in_the_right_mode_is_fine(self):
        u = FakeUser32(real=False)
        self.assertFalse(display.ensure_mode(1600, 1200, lambda m: None, u))
        self.assertEqual(u.changes, [])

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
        self.assertIn("-2（BADMODE）", str(c.exception))
        self.assertIn("--keep-display", str(c.exception))
        self.assertEqual(display.find_virtual(u)[1], (1600, 1200, 60))

    def test_refused_change_raises(self):
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, lambda m: None, FakeUser32(change_result=-1))
        self.assertIn("切换时 ChangeDisplaySettingsEx 返回 -1（FAILED）", str(c.exception))
        self.assertIn("现在是 1600x1200@60", str(c.exception))
        self.assertIn("--keep-display", str(c.exception))

    def test_refused_change_reports_the_mode_the_display_ended_up_in(self):
        class HalfDone(FakeUser32):                                    # 返回要重启，但分辨率其实已经变了
            def ChangeDisplaySettingsExW(self, name, ref, _hwnd, flags, _param):
                r = super().ChangeDisplaySettingsExW(name, ref, _hwnd, flags, _param)
                return r if flags == 0x2 else 1
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, lambda m: None, HalfDone())
        self.assertIn("返回 1（RESTART）", str(c.exception))
        self.assertIn("现在是 2048x1536@60", str(c.exception))

    def test_unknown_return_code_is_reported_as_a_bare_number(self):
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, lambda m: None, FakeUser32(change_result=-9))
        self.assertIn("返回 -9。", str(c.exception))

    def test_change_that_reports_success_but_did_not_take_effect_raises(self):
        logs = []
        with self.assertRaises(RuntimeError) as c:
            display.ensure_mode(2048, 1536, logs.append, FakeUser32(sticks=False))
        self.assertIn("仍是 1600x1200", str(c.exception))
        self.assertIn("--keep-display", str(c.exception))
        self.assertEqual(logs, [])


class ScaleTest(unittest.TestCase):
    """读 / 设某块屏的缩放。全部用假的 user32：真的设置接口在测试里一次都不调。"""

    def test_get_scale_reads_current_recommended_and_allowed(self):
        u = FakeUser32()
        self.assertEqual(display.get_scale(VIRT, u), (150, 100, [100, 125, 150, 175, 200, 225, 250]))
        self.assertEqual(display.get_scale(REAL, u), (150, 150, [100, 125, 150, 175]))
        self.assertEqual(u.scale_sets, [])

    def test_get_scale_errors_are_runtime_errors(self):
        u = FakeUser32()
        with self.assertRaises(RuntimeError) as c:
            display.get_scale("\\\\.\\DISPLAY42", u)
        self.assertIn("DISPLAY42", str(c.exception))
        u.get_result = 87
        with self.assertRaises(RuntimeError) as c:
            display.get_scale(VIRT, u)
        self.assertIn("读不到", str(c.exception))
        u = FakeUser32()
        u.query_result = 5
        with self.assertRaises(RuntimeError):
            display.get_scale(VIRT, u)
        u = FakeUser32()
        u.scales[VIRT] = [-11, 3, 5]                                   # 推荐档位落在档位表外面：不认识，不硬算
        with self.assertRaises(RuntimeError):
            display.get_scale(VIRT, u)

    def test_current_offset_outside_the_range_is_clamped_not_an_error(self):
        # 切分辨率后推荐档位和上限会变，系统记着的当前偏移可能落到范围外（实际生效的是夹回范围后的那一档）
        u = FakeUser32()
        u.scales[VIRT] = [0, 4, 2]                                     # 记着 200%，现在最多只到 150%
        self.assertEqual(display.get_scale(VIRT, u), (150, 100, [100, 125, 150]))
        self.assertFalse(display.ensure_scale(150, lambda m: None, u))  # 已经是 150%，不用设
        logs = []
        self.assertTrue(display.ensure_scale(125, logs.append, u))
        self.assertEqual(u.scale_sets, [(VIRT, 1)])
        self.assertIn("从 150% 改为 125%", logs[0])
        u.scales[VIRT] = [-1, -3, 2]                                   # 低于下限：按下限（100%）算
        self.assertEqual(display.get_scale(VIRT, u), (100, 125, [100, 125, 150, 175]))

    def test_ensure_scale_sets_only_the_virtual_display_and_logs_how_to_undo(self):
        u, logs = FakeUser32(), []
        self.assertTrue(display.ensure_scale(200, logs.append, u))
        self.assertEqual(u.scale_sets, [(VIRT, 4)])                    # 200% 是从推荐档位（100%）往上数第 4 档
        self.assertEqual(u.scales[REAL], [-2, 0, 1])                   # 别的屏一个字段都没动
        self.assertNotIn(REAL, u.scale_reads)                          # 连读都没读
        self.assertEqual(len(logs), 1)
        self.assertIn(f"虚拟屏 {VIRT} 的缩放从 150% 改为 200%", logs[0])
        self.assertIn("改回 150%", logs[0])
        self.assertEqual(display.get_scale(VIRT, u)[0], 200)

    def test_offset_is_relative_to_the_recommended_step(self):
        u = FakeUser32()
        u.scales[VIRT] = [-2, 2, 2]                                    # 推荐 150%，可选 100～200%，现在 200%
        self.assertTrue(display.ensure_scale(150, lambda m: None, u))
        self.assertEqual(u.scale_sets, [(VIRT, 0)])
        self.assertTrue(display.ensure_scale(100, lambda m: None, u))
        self.assertEqual(u.scale_sets[-1], (VIRT, -2))

    def test_scale_already_right_changes_nothing(self):
        u, logs = FakeUser32(), []
        self.assertFalse(display.ensure_scale(150, logs.append, u))
        self.assertEqual((u.scale_sets, logs), ([], []))

    def test_scale_outside_what_the_display_offers_is_refused(self):
        u = FakeUser32()
        for pct in (300, 110):                                         # 300% 超出可选范围；110% 不是系统的档位
            with self.assertRaises(RuntimeError) as c:
                display.ensure_scale(pct, lambda m: None, u)
            self.assertIn(f"{pct}%", str(c.exception))
            self.assertIn("100、125、150、175、200、225、250", str(c.exception))
        self.assertEqual(u.scale_sets, [])

    def test_virtual_display_as_the_only_display_keeps_its_scale(self):
        for u in (FakeUser32(real=False), FakeUser32(unreadable=[REAL])):
            logs = []
            with self.assertRaises(RuntimeError) as c:
                display.ensure_scale(200, logs.append, u)
            self.assertIn("虚拟屏是唯一一块屏", str(c.exception))
            self.assertEqual((u.scale_sets, u.scale_reads, logs), ([], [], []))

    def test_no_or_two_virtual_displays_never_set_anything(self):
        two = FakeUser32()
        two.devices[2][2], two.devices[2][3] = 0x1, (1024, 768, 60)
        for u in (FakeUser32(virtual=False), two):
            with self.assertRaises(RuntimeError):
                display.ensure_scale(200, lambda m: None, u)
            self.assertEqual(u.scale_sets, [])

    def test_refused_set_raises(self):
        u, logs = FakeUser32(), []
        u.set_result = 5
        with self.assertRaises(RuntimeError) as c:
            display.ensure_scale(200, logs.append, u)
        self.assertIn("DisplayConfigSetDeviceInfo 返回 5", str(c.exception))
        self.assertEqual(logs, [])

    def test_set_that_reports_success_but_did_not_take_effect_raises(self):
        u, logs = FakeUser32(), []
        u.scale_sticks = False
        with self.assertRaises(RuntimeError) as c:
            display.ensure_scale(200, logs.append, u)
        self.assertIn("仍是 150%", str(c.exception))
        self.assertEqual(logs, [])

    def test_structure_sizes(self):  # 这几个结构只用定宽整数，哪个平台都一样大；设备名那个含 wchar，只在 Windows 上比
        self.assertEqual(ctypes.sizeof(display._PathInfo), 72)
        self.assertEqual(ctypes.sizeof(display._ModeInfo), 64)
        self.assertEqual((ctypes.sizeof(display._ScaleGet), ctypes.sizeof(display._ScaleSet)), (32, 24))


class FakeWindll:
    """假的 ctypes.windll：只够 scale_percent 用。记下调用顺序；没设 DPI 感知时像真系统一样报 96。"""

    def __init__(self, dpi=144, aware_error=None):
        self.calls, self.aware, self.user32, self.shcore = [], False, mock.Mock(), mock.Mock()
        self.user32.MonitorFromPoint.return_value = 7

        def set_aware(level):
            self.calls.append(("aware", level))
            if aware_error:
                raise aware_error
            self.aware = True

        def get_dpi(_mon, _kind, x, y):
            self.calls.append("dpi")
            x._obj.value = y._obj.value = dpi if self.aware else 96
            return 0

        self.shcore.SetProcessDpiAwareness.side_effect = set_aware
        self.shcore.GetDpiForMonitor.side_effect = get_dpi


class ScalePercentTest(unittest.TestCase):
    def _scale(self, windll):
        with mock.patch.object(ctypes, "windll", windll, create=True):
            return display.scale_percent((1920, 0, 3520, 1200))

    def test_declares_dpi_awareness_before_asking(self):  # 不先声明，系统对谁都报 100%
        w = FakeWindll(dpi=144)
        self.assertEqual(self._scale(w), 150)
        self.assertEqual(w.calls, [("aware", 2), "dpi"])

    def test_failing_to_declare_awareness_is_ignored(self):
        self.assertEqual(self._scale(FakeWindll(aware_error=OSError("E_ACCESSDENIED"))), 100)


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
        scale = display.scale_percent((0, 0, 1, 1))
        if scale is not None:
            self.assertIsInstance(scale, int)
            self.assertTrue(100 <= scale <= 500, scale)

    def test_reading_the_scale_of_the_virtual_display(self):  # 只读：QueryDisplayConfig + DisplayConfigGetDeviceInfo
        self.assertEqual(ctypes.sizeof(display._SourceName), 84)
        try:
            name = display.find_virtual()[0]
        except RuntimeError:
            self.skipTest("这台机器上没有虚拟屏")
        current, recommended, allowed = display.get_scale(name)
        self.assertIn(current, allowed)
        self.assertIn(recommended, allowed)
        self.assertTrue(set(allowed) <= set(display.SCALE_STEPS), allowed)


if __name__ == "__main__":
    unittest.main()
