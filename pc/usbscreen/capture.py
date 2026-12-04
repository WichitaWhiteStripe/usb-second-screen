"""用 GDI 抓桌面上的一块矩形，作清晰度测量的原图。只在 Windows 上能用；导入不碰 Windows 接口。"""
import ctypes
from ctypes import wintypes as wt

_SRCCOPY = 0x00CC0020


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
                ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


def grab(rect):
    """桌面矩形 (left, top, right, bottom)（物理像素）→ BGRA 字节，自上而下，每像素 4 字节。不含鼠标指针。

    调用前进程必须已是每显示器 DPI 感知（cursor.monitor_rect 会设置），否则坐标会被系统缩放。
    """
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    for fn in (user32.GetDC, gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap, gdi32.SelectObject):
        fn.restype = ctypes.c_void_p
    left, top, right, bottom = rect
    w, h = right - left, bottom - top
    vp = ctypes.c_void_p
    screen = user32.GetDC(None)
    mem = gdi32.CreateCompatibleDC(vp(screen))
    bmp = gdi32.CreateCompatibleBitmap(vp(screen), w, h)
    try:
        old = gdi32.SelectObject(vp(mem), vp(bmp))
        ok = gdi32.BitBlt(vp(mem), 0, 0, w, h, vp(screen), left, top, _SRCCOPY)
        gdi32.SelectObject(vp(mem), vp(old))  # GetDIBits 要求位图没被选进任何设备
        if not ok:
            raise OSError("BitBlt 失败")
        info = BITMAPINFOHEADER(biSize=ctypes.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h, biPlanes=1, biBitCount=32)
        buf = ctypes.create_string_buffer(w * h * 4)
        if gdi32.GetDIBits(vp(mem), vp(bmp), 0, h, buf, ctypes.byref(info), 0) != h:
            raise OSError("GetDIBits 失败")
        return buf.raw
    finally:
        gdi32.DeleteObject(vp(bmp))
        gdi32.DeleteDC(vp(mem))
        user32.ReleaseDC(None, vp(screen))
