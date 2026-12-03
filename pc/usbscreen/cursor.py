"""低级鼠标钩子：鼠标一动就回调 (x, y, 是否在虚拟屏内)，x/y 为相对虚拟屏的 0~1。"""
import ctypes
import ctypes.wintypes as wt
import threading
import time

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, ctypes.c_ulong]
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
_tick_dll = ctypes.PyDLL("kernel32")  # PyDLL 调用不释放 GIL；windll 每次调用都要放掉再抢回，钩子线程会白等
_tick_dll.GetTickCount.restype = ctypes.c_ulong
_tick_dll.GetTickCount.argtypes = []
WM_MOUSEMOVE, WM_QUIT, WH_MOUSE_LL, PM_NOREMOVE = 0x0200, 0x0012, 14, 0


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", ctypes.c_ulong), ("flags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", ctypes.c_ulong)]


def _dpi_aware():
    # 重复调用返回 E_ACCESSDENIED 是预期的，无害
    ctypes.windll.shcore.SetProcessDpiAwareness(2)


def normalize(x, y, rect):
    """物理像素坐标 -> (0~1 的 x, y, 是否在矩形内)；左/上含，右/下不含。"""
    left, top, right, bottom = rect
    return (x - left) / (right - left), (y - top) / (bottom - top), left <= x < right and top <= y < bottom


def current_pos(rect):
    """当前鼠标位置 -> 和 normalize 一样的 (x, y, 是否在矩形内)；系统不给位置时返回 None。"""
    _dpi_aware()
    pt = wt.POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        return None
    return normalize(pt.x, pt.y, rect)


def monitor_rect(width, height):
    _dpi_aware()
    found = []
    proc_t = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(wt.RECT), ctypes.c_long)

    def cb(hmon, _hdc, _rc, _data):
        mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        user32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi))
        r = mi.rcMonitor
        if (r.right - r.left, r.bottom - r.top) == (width, height):
            found.append((r.left, r.top, r.right, r.bottom))
        return 1

    user32.EnumDisplayMonitors(None, None, proc_t(cb), 0)
    if not found:
        raise RuntimeError(f"找不到 {width}x{height} 的显示器")
    return found[0]


def primary_size():
    """主屏的物理像素 (宽, 高)；主屏左上角就是桌面坐标 (0, 0)。"""
    _dpi_aware()
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


def run_hook(rect, on_move, stop, on_delay=None, on_cb_us=None):
    """阻塞跑消息循环，stop 置位后返回。

    on_delay（可选）每次鼠标移动回调一次，参数是「系统产生事件到本回调入口」的毫秒数
    （钩子结构体里的时间戳与 GetTickCount 之差；单位 ms，分辨率约 15.6 ms，只能看有没有明显排队）。
    on_cb_us（可选）每次鼠标移动回调一次，参数是本回调自身耗时（微秒，perf_counter_ns 量，
    含 on_move/on_delay，不含 CallNextHookEx），这才是拖慢系统鼠标的那一段。
    两者和 on_move 一样在钩子线程里，必须不阻塞。

    on_move 在钩子线程里调用，必须不阻塞：回调超过 LowLevelHooksTimeout（默认约 300ms）
    Windows 会悄悄摘掉钩子，慢回调还会让全系统鼠标卡顿。调用方只存最新位置，由别的线程去发。
    """
    _dpi_aware()

    @HOOKPROC  # proc 必须活到 UnhookWindowsHookEx（它是仍在运行的函数的局部变量）
    def proc(code, wparam, lparam):
        if code == 0 and wparam == WM_MOUSEMOVE:
            t0 = time.perf_counter_ns()
            info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            pt = info.pt
            try:
                if on_delay is not None:
                    on_delay((_tick_dll.GetTickCount() - info.time) & 0xFFFFFFFF)
                on_move(*normalize(pt.x, pt.y, rect))
            except Exception:
                pass  # 发送失败由会话自己发现并结束，钩子不能抛异常
            if on_cb_us is not None:
                try:
                    on_cb_us((time.perf_counter_ns() - t0) // 1000)
                except Exception:
                    pass
        return user32.CallNextHookEx(None, code, wparam, lparam)

    tid = kernel32.GetCurrentThreadId()
    hook = user32.SetWindowsHookExW(WH_MOUSE_LL, proc, kernel32.GetModuleHandleW(None), 0)
    if not hook:
        raise OSError("安装鼠标钩子失败")

    msg = wt.MSG()
    user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)  # 先建好本线程消息队列，WM_QUIT 才不会丢

    def waiter():
        stop.wait()
        for _ in range(100):
            if user32.PostThreadMessageW(tid, WM_QUIT, 0, 0):
                return
            time.sleep(0.01)

    threading.Thread(target=waiter, daemon=True).start()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        pass
    user32.UnhookWindowsHookEx(ctypes.c_void_p(hook))
