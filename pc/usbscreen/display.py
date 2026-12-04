"""虚拟屏的显示模式：查当前分辨率、列出驱动提供的模式、切换分辨率、读缩放比例、设缩放比例。只在 Windows 上能用。

切换用 ChangeDisplaySettingsExW，不需要管理员权限；前提是驱动的模式表里有这个分辨率。
切之前先让系统试一遍（CDS_TEST），切之后重新读一遍确认真的变了，哪一步不对都报错，并写明虚拟屏现在是什么分辨率；
虚拟屏是唯一一块屏时不自动切（切坏了就看不到任何画面）。这几类「没切成」的报错带 --keep-display 的提示；
找不到虚拟屏、找到不止一块、模式表里没有、读不到当前模式这几类不带（那不是手动切一下能绕开的）
（Virtual Display Driver 的模式表在 C:\\VirtualDisplayDriver\\vdd_settings.xml，本程序不改它）。
缩放（「设置 → 系统 → 屏幕」里「缩放」那一项）用 DisplayConfigGetDeviceInfo / DisplayConfigSetDeviceInfo 的类型 -3 / -4 读和设：
系统设置自己用的就是它，但微软没有公开文档；值是「相对这块屏推荐档位的偏移」，档位表见 SCALE_STEPS。
只动虚拟屏，别的屏不读也不写；虚拟屏是唯一一块屏时同样不动；设完重新读一遍确认。
导入本模块不碰 Windows 接口（WSL 上也能导入），调用时才取 user32。
"""
import ctypes
from ctypes import wintypes as wt

VIRTUAL_NAME = "Virtual Display Driver"  # 显示适配器的名字里含这一段的就是虚拟屏
_ATTACHED = 0x1                          # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
_MIRRORING = 0x8                         # DISPLAY_DEVICE_MIRRORING_DRIVER：远程控制软件装的镜像驱动，不是能看的屏
_CURRENT = -1                            # ENUM_CURRENT_SETTINGS
_DM_SIZE_FREQ = 0x80000 | 0x100000 | 0x400000  # DM_PELSWIDTH | DM_PELSHEIGHT | DM_DISPLAYFREQUENCY
_CDS_UPDATEREGISTRY, _CDS_TEST = 0x1, 0x2
_RESULTS = {1: "RESTART", -1: "FAILED", -2: "BADMODE", -3: "NOTUPDATED", -4: "BADFLAGS", -5: "BADPARAM",
            -6: "BADDUALVIEW"}           # ChangeDisplaySettingsEx 的返回码（DISP_CHANGE_*）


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


SCALE_STEPS = (100, 125, 150, 175, 200, 225, 250, 300, 350, 400, 450, 500)  # Windows 缩放的全部档位（百分比）
_QDC_ONLY_ACTIVE_PATHS = 2
_DC_SOURCE_NAME, _DC_GET_SCALE, _DC_SET_SCALE = 1, -3, -4  # DISPLAYCONFIG_DEVICE_INFO_TYPE；后两个没有公开


# 下面几个结构只用定宽整数（wintypes 的 LONG、BOOL 在 Linux 上是 8 字节，而且没有 UINT32）
class _LUID(ctypes.Structure):
    _fields_ = [("LowPart", ctypes.c_uint32), ("HighPart", ctypes.c_int32)]


class _DcHeader(ctypes.Structure):       # DISPLAYCONFIG_DEVICE_INFO_HEADER
    _fields_ = [("type", ctypes.c_int32), ("size", ctypes.c_uint32), ("adapterId", _LUID), ("id", ctypes.c_uint32)]


class _SourceName(ctypes.Structure):     # DISPLAYCONFIG_SOURCE_DEVICE_NAME
    _fields_ = [("header", _DcHeader), ("viewGdiDeviceName", wt.WCHAR * 32)]


class _ScaleGet(ctypes.Structure):       # 类型 -3：可选范围和当前值，都是相对推荐档位的偏移
    _fields_ = [("header", _DcHeader), ("minRel", ctypes.c_int32), ("curRel", ctypes.c_int32), ("maxRel", ctypes.c_int32)]


class _ScaleSet(ctypes.Structure):       # 类型 -4：要设成的偏移
    _fields_ = [("header", _DcHeader), ("rel", ctypes.c_int32)]


class _PathSource(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("statusFlags", ctypes.c_uint32)]


class _PathTarget(ctypes.Structure):
    _fields_ = [("adapterId", _LUID), ("id", ctypes.c_uint32), ("modeInfoIdx", ctypes.c_uint32),
                ("outputTechnology", ctypes.c_uint32), ("rotation", ctypes.c_uint32), ("scaling", ctypes.c_uint32),
                ("refreshNum", ctypes.c_uint32), ("refreshDen", ctypes.c_uint32), ("scanLineOrdering", ctypes.c_uint32),
                ("targetAvailable", ctypes.c_int32), ("statusFlags", ctypes.c_uint32)]


class _PathInfo(ctypes.Structure):       # DISPLAYCONFIG_PATH_INFO
    _fields_ = [("sourceInfo", _PathSource), ("targetInfo", _PathTarget), ("flags", ctypes.c_uint32)]


class _ModeInfo(ctypes.Structure):       # DISPLAYCONFIG_MODE_INFO；内容用不到，只要大小对
    _fields_ = [("infoType", ctypes.c_uint32), ("id", ctypes.c_uint32), ("adapterId", _LUID), ("data", ctypes.c_byte * 48)]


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


def _attached(user32):
    """所有已接入桌面的显示器：[(设备名, 适配器名, 状态标志, (宽, 高, 刷新率))]；读不到当前模式的记成 (0, 0, 0)。"""
    out, i = [], 0
    while True:
        dd = DISPLAY_DEVICEW()
        dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        if not user32.EnumDisplayDevicesW(None, i, ctypes.byref(dd), 0):
            return out
        i += 1
        if dd.StateFlags & _ATTACHED:
            try:
                current = _current(user32, dd.DeviceName)
            except RuntimeError:
                current = (0, 0, 0)
            out.append((dd.DeviceName, dd.DeviceString, dd.StateFlags, current))


def list_displays(user32=None):
    """所有已接入桌面的显示器：[(设备名, 适配器名, (宽, 高, 刷新率))]。只读。

    哪块屏读不到当前模式就记成 (0, 0, 0)，不耽误列出别的屏。
    """
    return [(name, adapter, mode) for name, adapter, _flags, mode in _attached(user32 or ctypes.windll.user32)]


def find_virtual(user32=None):
    """返回虚拟屏的 (设备名, 当前 (宽, 高, 刷新率), 模式集合)；找不到、或找到不止一块，抛 RuntimeError。只读。"""
    user32 = user32 or ctypes.windll.user32
    found = [(name, current) for name, adapter, current in list_displays(user32) if VIRTUAL_NAME in adapter]
    if not found:
        raise RuntimeError(f"找不到虚拟屏（显示适配器名字里含「{VIRTUAL_NAME}」、且已接入桌面的）")
    if len(found) > 1:
        raise RuntimeError(f"有 {len(found)} 块虚拟屏接入了桌面（{'、'.join(n for n, _ in found)}），"
                           "分不清该用哪一块；在虚拟显示驱动的配置里只留一块")
    name, current = found[0]
    modes, j = set(), 0
    while True:
        m = _mode()
        if not user32.EnumDisplaySettingsW(name, j, ctypes.byref(m)):
            break
        modes.add((m.dmPelsWidth, m.dmPelsHeight, m.dmDisplayFrequency))
        j += 1
    return name, current, modes


def _has_other_display(user32, name):
    """除了 name 之外还有没有能看的屏：改坏了要靠它改回去。读不到模式的屏、镜像驱动不算数。"""
    return any(n != name and mode[:2] != (0, 0) and not flags & _MIRRORING
               for n, _adapter, flags, mode in _attached(user32))


def ensure_mode(width, height, log, user32=None):
    """让虚拟屏处在 width×height；已经是就不动。切了返回 True。

    哪里不对都抛 RuntimeError。虚拟屏是唯一一块屏、系统试切不通过、真切被拒、切完没变：说明里带
    「手动改好再加 --keep-display」的办法；找不到虚拟屏（或不止一块）、模式表里没有、读不到当前模式：不带。
    """
    user32 = user32 or ctypes.windll.user32
    name, current, modes = find_virtual(user32)
    target = decide(current, modes, width, height)
    if target is None:
        return False
    hint = "可以在「设置 → 系统 → 屏幕」里手动把虚拟屏改成这个分辨率，再加 --keep-display 启动"
    if not _has_other_display(user32, name):
        raise RuntimeError("虚拟屏是唯一一块屏，自动切分辨率可能让你看不到任何画面，已跳过；"
                           "请接上/打开内屏后再试，或用 --keep-display 并在显示设置里手动切")
    dm = _mode()
    if not user32.EnumDisplaySettingsW(name, _CURRENT, ctypes.byref(dm)):
        raise RuntimeError(f"读不到 {name} 的当前显示模式")
    dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency = target
    dm.dmFields = _DM_SIZE_FREQ
    for flags, what in ((_CDS_TEST, "试切"), (_CDS_UPDATEREGISTRY, "切换")):  # 试切通过了才真切
        r = user32.ChangeDisplaySettingsExW(name, ctypes.byref(dm), None, flags, None)
        if r != 0:
            code = f"{r}（{_RESULTS[r]}）" if r in _RESULTS else str(r)
            try:                         # 被拒了也可能已经改了一半，把实际状态写出来
                now = "现在是 %dx%d@%d" % _current(user32, name)
            except RuntimeError:
                now = "现在的分辨率读不到"
            raise RuntimeError(f"把虚拟屏切到 {width}x{height} 失败：{what}时 ChangeDisplaySettingsEx 返回 {code}。"
                               f"虚拟屏{now}。{hint}")
    now = _current(user32, name)
    if now[:2] != (width, height):
        raise RuntimeError(f"系统说切换成功，但虚拟屏仍是 {now[0]}x{now[1]}，不是 {width}x{height}。{hint}")
    log(f"虚拟屏 {name} 从 {current[0]}x{current[1]}@{current[2]} 切到 {now[0]}x{now[1]}@{now[2]}。"
        f"要恢复：用另一种模式启动本程序，或在「设置 → 系统 → 屏幕」里把这块屏改回 {current[0]}x{current[1]}")
    return True


def _scale_source(user32, name):
    """GDI 设备名（\\\\.\\DISPLAYn）→ DisplayConfig 里这块屏的 (适配器号, 源号)。只读。"""
    n_paths, n_modes = ctypes.c_uint32(), ctypes.c_uint32()
    if user32.GetDisplayConfigBufferSizes(_QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), ctypes.byref(n_modes)):
        raise RuntimeError("读不到显示配置（GetDisplayConfigBufferSizes 失败）")
    paths, modes = (_PathInfo * n_paths.value)(), (_ModeInfo * n_modes.value)()
    if user32.QueryDisplayConfig(_QDC_ONLY_ACTIVE_PATHS, ctypes.byref(n_paths), paths, ctypes.byref(n_modes), modes, None):
        raise RuntimeError("读不到显示配置（QueryDisplayConfig 失败）")
    for path in paths[:n_paths.value]:
        sn = _SourceName()
        sn.header.type, sn.header.size = _DC_SOURCE_NAME, ctypes.sizeof(_SourceName)
        sn.header.adapterId, sn.header.id = path.sourceInfo.adapterId, path.sourceInfo.id
        if user32.DisplayConfigGetDeviceInfo(ctypes.byref(sn)) == 0 and sn.viewGdiDeviceName == name:
            return path.sourceInfo.adapterId, path.sourceInfo.id
    raise RuntimeError(f"显示配置里找不到 {name}")


def _read_scale(user32, name, source):
    """返回 (当前百分比, 推荐百分比, 可选百分比列表, 推荐档位在 SCALE_STEPS 里的下标)。"""
    g = _ScaleGet()
    g.header.type, g.header.size, (g.header.adapterId, g.header.id) = _DC_GET_SCALE, ctypes.sizeof(_ScaleGet), source
    if user32.DisplayConfigGetDeviceInfo(ctypes.byref(g)):
        raise RuntimeError(f"读不到 {name} 的缩放")
    rec = -g.minRel  # 可选范围从 100% 起，所以最小偏移的相反数就是推荐档位的下标
    if not (g.minRel <= g.maxRel and 0 <= rec and rec + g.maxRel < len(SCALE_STEPS)):
        raise RuntimeError(f"{name} 的缩放读出来对不上档位表（偏移 最小 {g.minRel}、当前 {g.curRel}、最大 {g.maxRel}）")
    # 切分辨率后推荐档位和上限会变，系统记着的当前偏移可能落在范围外；实际生效的是夹回范围后的那一档
    cur = min(max(g.curRel, g.minRel), g.maxRel)
    return SCALE_STEPS[rec + cur], SCALE_STEPS[rec], list(SCALE_STEPS[:rec + g.maxRel + 1]), rec


def get_scale(name, user32=None):
    """name（\\\\.\\DISPLAYn）这块屏的缩放：(当前百分比, 推荐百分比, 可选百分比列表)。只读；读不到抛 RuntimeError。"""
    user32 = user32 or ctypes.windll.user32
    return _read_scale(user32, name, _scale_source(user32, name))[:3]


def ensure_scale(percent, log, user32=None):
    """让虚拟屏的缩放是 percent；已经是就不动。改了返回 True。只动虚拟屏，别的屏不读也不写。

    哪里不对都抛 RuntimeError：找不到虚拟屏（或不止一块）、虚拟屏是唯一一块屏（和切分辨率一样不碰）、
    这块屏没有这一档、系统拒绝、设完没变。
    """
    user32 = user32 or ctypes.windll.user32
    name = find_virtual(user32)[0]
    if not _has_other_display(user32, name):
        raise RuntimeError("虚拟屏是唯一一块屏，不自动改它的缩放")
    source = _scale_source(user32, name)
    current, _recommended, allowed, rec = _read_scale(user32, name, source)
    if current == percent:
        return False
    if percent not in allowed:
        raise RuntimeError(f"{percent}% 不在 {name} 可选的缩放（{'、'.join(map(str, allowed))}）里")
    s = _ScaleSet()
    s.header.type, s.header.size, (s.header.adapterId, s.header.id) = _DC_SET_SCALE, ctypes.sizeof(_ScaleSet), source
    s.rel = SCALE_STEPS.index(percent) - rec
    r = user32.DisplayConfigSetDeviceInfo(ctypes.byref(s))
    if r != 0:
        raise RuntimeError(f"DisplayConfigSetDeviceInfo 返回 {r}，{name} 的缩放仍是 {current}%")
    now = _read_scale(user32, name, source)[0]
    if now != percent:
        raise RuntimeError(f"系统说设好了，但 {name} 的缩放仍是 {now}%，不是 {percent}%")
    log(f"虚拟屏 {name} 的缩放从 {current}% 改为 {percent}%。"
        f"要恢复：在「设置 → 系统 → 屏幕」里选中这块屏，把「缩放」改回 {current}%（别的屏没有动）")
    return True


def scale_percent(rect):
    """rect（桌面矩形，物理像素）所在显示器的 Windows 缩放百分比；读不到返回 None。"""
    try:
        user32, shcore = ctypes.windll.user32, ctypes.windll.shcore
        try:
            shcore.SetProcessDpiAwareness(2)  # 不先声明，系统对谁都报 100%；重复调用返回 E_ACCESSDENIED 是预期的，无害
        except (AttributeError, OSError):
            pass
        user32.MonitorFromPoint.restype = ctypes.c_void_p
        mon = user32.MonitorFromPoint(wt.POINT(rect[0] + 1, rect[1] + 1), 2)  # MONITOR_DEFAULTTONEAREST
        x, y = ctypes.c_uint(), ctypes.c_uint()
        if shcore.GetDpiForMonitor(ctypes.c_void_p(mon), 0, ctypes.byref(x), ctypes.byref(y)) != 0:  # MDT_EFFECTIVE_DPI
            return None
        return round(x.value * 100 / 96)
    except (AttributeError, OSError):
        return None
