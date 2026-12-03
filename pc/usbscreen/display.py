"""虚拟屏的显示模式：查当前分辨率、列出驱动提供的模式、切换分辨率、读缩放比例。只在 Windows 上能用。

切换用 ChangeDisplaySettingsExW，不需要管理员权限；前提是驱动的模式表里有这个分辨率。
切之前先让系统试一遍（CDS_TEST），切之后重新读一遍确认真的变了，哪一步不对都报错，不留半截状态
（Virtual Display Driver 的模式表在 C:\\VirtualDisplayDriver\\vdd_settings.xml，本程序不改它）。
导入本模块不碰 Windows 接口（WSL 上也能导入），调用时才取 user32。
"""
import ctypes
from ctypes import wintypes as wt

VIRTUAL_NAME = "Virtual Display Driver"  # 显示适配器的名字里含这一段的就是虚拟屏
_ATTACHED = 0x1                          # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
_CURRENT = -1                            # ENUM_CURRENT_SETTINGS
_DM_SIZE_FREQ = 0x80000 | 0x100000 | 0x400000  # DM_PELSWIDTH | DM_PELSHEIGHT | DM_DISPLAYFREQUENCY
_CDS_UPDATEREGISTRY, _CDS_TEST = 0x1, 0x2


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("DeviceName", wt.WCHAR * 32), ("DeviceString", wt.WCHAR * 128),
                ("StateFlags", wt.DWORD), ("DeviceID", wt.WCHAR * 128), ("DeviceKey", wt.WCHAR * 128)]


class DEVMODEW(ctypes.Structure):
    _fields_ = [("dmDeviceName", wt.WCHAR * 32), ("dmSpecVersion", wt.WORD), ("dmDriverVersion", wt.WORD),
                ("dmSize", wt.WORD), ("dmDriverExtra", wt.WORD), ("dmFields", wt.DWORD),
                ("dmPositionX", wt.LONG), ("dmPositionY", wt.LONG), ("dmDisplayOrientation", wt.DWORD),
                ("dmDisplayFixedOutput", wt.DWORD), ("dmColor", wt.SHORT), ("dmDuplex", wt.SHORT),
                ("dmYResolution", wt.SHORT), ("dmTTOption", wt.SHORT), ("dmCollate", wt.SHORT),
                ("dmFormName", wt.WCHAR * 32), ("dmLogPixels", wt.WORD), ("dmBitsPerPel", wt.DWORD),
                ("dmPelsWidth", wt.DWORD), ("dmPelsHeight", wt.DWORD), ("dmDisplayFlags", wt.DWORD),
                ("dmDisplayFrequency", wt.DWORD), ("dmICMMethod", wt.DWORD), ("dmICMIntent", wt.DWORD),
                ("dmMediaType", wt.DWORD), ("dmDitherType", wt.DWORD), ("dmReserved1", wt.DWORD),
                ("dmReserved2", wt.DWORD), ("dmPanningWidth", wt.DWORD), ("dmPanningHeight", wt.DWORD)]


def decide(current, modes, width, height, hz=60):
    """纯逻辑：要不要切、能不能切。

    current：(宽, 高, 刷新率)；modes：驱动提供的 (宽, 高, 刷新率) 集合。
    返回 None（已经是这个分辨率，不用动）或要切到的 (宽, 高, 刷新率)；模式表里没有这个分辨率抛 RuntimeError。
    刷新率优先用 hz，没有就用这个分辨率下最高的。
    """
    if current[:2] == (width, height):
        return None
    rates = sorted(m[2] for m in modes if m[:2] == (width, height))
    if not rates:
        raise RuntimeError(f"虚拟屏的模式表里没有 {width}x{height}（在虚拟显示驱动的配置里加上这个分辨率后重启驱动）")
    return width, height, hz if hz in rates else rates[-1]


def _mode():
    dm = DEVMODEW()
    dm.dmSize = ctypes.sizeof(DEVMODEW)
    return dm


def _current(user32, name):
    dm = _mode()
    if not user32.EnumDisplaySettingsW(name, _CURRENT, ctypes.byref(dm)):
        raise RuntimeError(f"读不到 {name} 的当前显示模式")
    return dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency


def list_displays(user32=None):
    """所有已接入桌面的显示器：[(设备名, 适配器名, (宽, 高, 刷新率))]。只读。"""
    user32 = user32 or ctypes.windll.user32
    out, i = [], 0
    while True:
        dd = DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        if not user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
            return out
        i += 1
        if dd.StateFlags & _ATTACHED:
            out.append((dd.DeviceName, dd.DeviceString, _current(user32, dd.DeviceName)))


def find_virtual(user32=None):
    """返回虚拟屏的 (设备名, 当前 (宽, 高, 刷新率), 模式集合)；找不到抛 RuntimeError。只读。"""
    user32 = user32 or ctypes.windll.user32
    for name, adapter, current in list_displays(user32):
        if VIRTUAL_NAME not in adapter:
            continue
        modes, j = set(), 0
        while True:
            m = _mode()
            if not user32.EnumDisplaySettingsW(name, j, ctypes.byref(m)):
                break
            modes.add((m.dmPelsWidth, m.dmPelsHeight, m.dmDisplayFrequency))
            j += 1
        return name, current, modes
    raise RuntimeError(f"找不到虚拟屏（显示适配器名字里含「{VIRTUAL_NAME}」、且已接入桌面的）")


def ensure_mode(width, height, log, user32=None):
    """让虚拟屏处在 width×height；已经是就不动。切了返回 True。

    找不到虚拟屏、模式表里没有、系统试切不通过、切完没变：都抛 RuntimeError（说明里带着绕开的办法）。
    """
    user32 = user32 or ctypes.windll.user32
    name, current, modes = find_virtual(user32)
    target = decide(current, modes, width, height)
    if target is None:
        return False
    hint = "可以在「设置 → 系统 → 屏幕」里手动把虚拟屏改成这个分辨率，再加 --keep-display 启动"
    dm = _mode()
    if not user32.EnumDisplaySettingsW(name, _CURRENT, ctypes.byref(dm)):
        raise RuntimeError(f"读不到 {name} 的当前显示模式")
    dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency = target
    dm.dmFields = _DM_SIZE_FREQ
    for flags, what in ((_CDS_TEST, "试切"), (_CDS_UPDATEREGISTRY, "切换")):  # 试切通过了才真切
        r = user32.ChangeDisplaySettingsExW(name, ctypes.byref(dm), None, flags, None)
        if r != 0:
            raise RuntimeError(f"把虚拟屏切到 {width}x{height} 失败：{what}时 ChangeDisplaySettingsEx 返回 {r}。{hint}")
    now = _current(user32, name)
    if now[:2] != (width, height):
        raise RuntimeError(f"系统说切换成功，但虚拟屏仍是 {now[0]}x{now[1]}，不是 {width}x{height}。{hint}")
    log(f"虚拟屏 {name} 从 {current[0]}x{current[1]}@{current[2]} 切到 {now[0]}x{now[1]}@{now[2]}。"
        f"要恢复：用另一种模式启动本程序，或在「设置 → 系统 → 屏幕」里把这块屏改回 {current[0]}x{current[1]}")
    return True


def scale_percent(rect):
    """rect（桌面矩形，物理像素）所在显示器的 Windows 缩放百分比；读不到返回 None。"""
    try:
        user32, shcore = ctypes.windll.user32, ctypes.windll.shcore
        user32.MonitorFromPoint.restype = ctypes.c_void_p
        mon = user32.MonitorFromPoint(wt.POINT(rect[0] + 1, rect[1] + 1), 2)  # MONITOR_DEFAULTTONEAREST
        x, y = ctypes.c_uint(), ctypes.c_uint()
        if shcore.GetDpiForMonitor(ctypes.c_void_p(mon), 0, ctypes.byref(x), ctypes.byref(y)) != 0:  # MDT_EFFECTIVE_DPI
            return None
        return round(x.value * 100 / 96)
    except (AttributeError, OSError):
        return None
