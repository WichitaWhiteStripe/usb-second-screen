"""测量用的窗口：计时窗口（相机实拍用）、清晰度测试图、黑白翻转窗口。纯计算在模块顶层，tkinter 只在 run_* 里导入。"""
import os
import random
import tempfile
import threading
import time

BARS = [(255, 255, 255), (255, 255, 0), (0, 255, 255), (0, 255, 0),
        (255, 0, 255), (255, 0, 0), (0, 0, 255), (0, 0, 0)]
GRAYS = [32, 64, 96, 128, 160, 192, 224]  # 色条下面的灰阶行：核对范围和传递函数（纯色条只有 0 和 255，看不出灰阶偏没偏）


def timer_geometries(virt, primary, w=640, h=260):
    """返回 (笔记本屏上的窗口, 虚拟屏上的窗口)，各为 (x, y, 宽, 高)，两个窗口紧贴两屏交界。

    virt 是虚拟屏的桌面矩形 (left, top, right, bottom)；primary 是主屏 (宽, 高)，主屏左上角在 (0, 0)。
    """
    left, top, right, bottom = virt
    pw, ph = primary
    if (left, top, right, bottom) == (0, 0, pw, ph):
        raise ValueError("计时窗口需要笔记本屏和虚拟屏同时在用")
    if left >= pw:  # 虚拟屏在主屏右边
        y = max(top, 0) + 40
        return (pw - w, y, w, h), (left, y, w, h)
    if right <= 0:  # 在左边
        y = max(top, 0) + 40
        return (0, y, w, h), (right - w, y, w, h)
    x = max(left, 0) + 40
    if top >= ph:  # 在下边
        return (x, ph - h, w, h), (x, top, w, h)
    return (x, 0, w, h), (x, bottom - h, w, h)  # 在上边


def marquee_cell(elapsed_ms):
    """走马灯第几格亮：每 1/60 秒走一格，60 格一圈。"""
    return int(elapsed_ms * 60 // 1000) % 60


def marquee_mark(i):
    """第 i 格下方刻度线的档位：0 号格最高(2)，每 10 格一条高线(1)，其余短线(0)，慢动作视频里方便数格。"""
    return 2 if i == 0 else 1 if i % 10 == 0 else 0


def chart_regions(w, h):
    """测试图各区域的矩形 (left, top, right, bottom)。"""
    q, a, bar_top = h // 4, w // 4, h - h // 8
    gray_top = h - (h - bar_top) // 3
    return {"hlines": (0, 0, a, q), "vlines": (a, 0, 2 * a, q), "checker": (2 * a, 0, 3 * a, q),
            "text": (0, q, w, bar_top), "bars": (0, bar_top, w, gray_top), "grays": (0, gray_top, w, h)}


def chart_ppm(w, h):
    """测试图的像素部分（二进制 PPM）：1 像素横线对、竖线对、棋盘格、8 条色条、色条下面 7 级灰阶，其余留白给文字。"""
    r = chart_regions(w, h)
    q, a, bar_top, gray_top = r["hlines"][3], r["hlines"][2], r["bars"][1], r["grays"][1]
    black, white = b"\x00\x00\x00", b"\xff\xff\xff"
    stripes = (black + white) * (a // 2 + 2)

    def top_row(y):
        odd = y % 2
        return ((white if odd else black) * a + stripes[:3 * a]
                + stripes[3 * odd:3 * odd + 3 * a] + white * (w - 3 * a))

    rows = [top_row(0), top_row(1)]
    bar_w = w // 8
    bar_row = b"".join(bytes(c) * bar_w for c in BARS) + bytes(BARS[-1]) * (w - 8 * bar_w)
    gray_w = w // len(GRAYS)
    gray_row = b"".join(bytes((g, g, g)) * gray_w for g in GRAYS) + bytes([GRAYS[-1]] * 3) * (w - len(GRAYS) * gray_w)
    blank = white * w
    out = [b"P6\n%d %d\n255\n" % (w, h)]
    for y in range(h):
        out.append(rows[y % 2] if y < q else gray_row if y >= gray_top else bar_row if y >= bar_top else blank)
    return b"".join(out)


def text_px(points, scale_percent):
    """Windows 缩放下，这么多磅的字实际是多少物理像素高。"""
    return round(points * 96 / 72 * scale_percent / 100)


SAMPLE = "The quick brown fox jumps over the lazy dog 0123456789 敏捷的棕色狐狸跳过懒狗"
CODE = [("def ", "#0000ff"), ("split_frames", "#795e26"), ("(data: ", "#000000"), ("bytes", "#267f99"),
        (") -> ", "#000000"), ("list", "#267f99"), (":  ", "#000000"), ("# 注释 comment", "#008000")]


def _borderless(win, geom):
    x, y, w, h = geom
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    win.geometry(f"{w}x{h}+{x}+{y}")


def run_timer(virt, primary):
    """两个窗口同一次回调里写同一个毫秒数和走马灯；按 Esc 或点一下窗口退出。

    像素级精确依赖调用方先让进程进入每显示器 DPI 感知（cursor.monitor_rect 里设置），且须在创建 Tk 之前。
    Windows 上用 timeBeginPeriod(1) 把系统定时器精度提到 1 ms，退出时还原。
    """
    import tkinter as tk
    geoms = timer_geometries(virt, primary)
    winmm = None
    try:
        import ctypes
        winmm = ctypes.windll.winmm
        winmm.timeBeginPeriod(1)
    except (ImportError, AttributeError, OSError):
        winmm = None  # 非 Windows
    try:
        _timer_loop(tk, geoms)
    finally:
        if winmm is not None:
            winmm.timeEndPeriod(1)


def _timer_loop(tk, geoms):
    root = tk.Tk()
    wins = [root, tk.Toplevel(root)]
    labels, canvases = [], []
    for win, geom in zip(wins, geoms):
        _borderless(win, geom)
        win.configure(bg="white")
        lab = tk.Label(win, text="0", font=("Consolas", -140, "bold"), bg="white", fg="black", anchor="e")
        lab.pack(fill="x")
        cv = tk.Canvas(win, width=geom[2], height=80, bg="white", highlightthickness=0)
        cv.pack()
        cw = geom[2] // 60
        cells = [cv.create_rectangle(i * cw, 5, (i + 1) * cw - 1, 55, fill="#dddddd", outline="") for i in range(60)]
        for i in range(60):  # 刻度线：0 号格最高，每 10 格一条高线
            cv.create_line(i * cw + cw // 2, 57, i * cw + cw // 2, (62, 70, 78)[marquee_mark(i)], fill="black",
                           width=3 if i == 0 else 1)
        labels.append(lab)
        canvases.append((cv, cells))
        win.bind("<Escape>", lambda e: quit_())
        win.bind("<Button-1>", lambda e: quit_())
    wins[0].focus_force()
    t0 = time.perf_counter_ns()
    last = [0]
    pending = [None]

    def quit_():
        if pending[0] is not None:
            root.after_cancel(pending[0])
        root.destroy()

    def tick():
        ms = (time.perf_counter_ns() - t0) // 1_000_000
        cell = marquee_cell(ms)
        for lab, (cv, cells) in zip(labels, canvases):
            lab.configure(text=str(ms))
            cv.itemconfigure(cells[last[0]], fill="#dddddd")
            cv.itemconfigure(cells[cell], fill="black")
        last[0] = cell
        pending[0] = root.after(1, tick)

    tick()
    root.mainloop()


def _build_chart(tk, virt, scale_percent):
    """在虚拟屏上建全屏无边框的测试图窗口，返回 (root, canvas)。"""
    left, top, right, bottom = virt
    w, h = right - left, bottom - top
    root = tk.Tk()
    _borderless(root, (left, top, w, h))
    fd, path = tempfile.mkstemp(suffix=".ppm")
    with os.fdopen(fd, "wb") as f:
        f.write(chart_ppm(w, h))
    img = tk.PhotoImage(file=path)
    os.remove(path)
    cv = tk.Canvas(root, width=w, height=h, highlightthickness=0, bg="white")
    cv.image = img  # 留一个引用，不然图会被回收
    cv.pack()
    cv.create_image(0, 0, image=img, anchor="nw")
    y = chart_regions(w, h)["text"][1] + 20
    for pt in (9, 10, 11, 12):
        px = text_px(pt, scale_percent)
        cv.create_text(20, y, text=f"{pt}pt  {SAMPLE}", font=("Segoe UI", -px), fill="black", anchor="nw")
        y += px * 2
    px = text_px(11, scale_percent)
    for fg, bg in (("#ff0000", "#0000ff"), ("#00ff00", "#ff00ff")):
        cv.create_rectangle(0, y, w, y + px * 2, fill=bg, outline="")
        cv.create_text(20, y + px // 2, text=SAMPLE, font=("Segoe UI", -px), fill=fg, anchor="nw")
        y += px * 2 + 10
    x = 20
    for word, color in CODE:
        item = cv.create_text(x, y, text=word, font=("Consolas", -px), fill=color, anchor="nw")
        x = cv.bbox(item)[2]
    return root, cv


def run_chart(virt, scale_percent):
    """在虚拟屏上全屏显示测试图；按 Esc 或点一下窗口退出。

    像素级精确依赖调用方先让进程进入每显示器 DPI 感知（cursor.monitor_rect 里设置），且须在创建 Tk 之前。
    """
    import tkinter as tk
    root, _ = _build_chart(tk, virt, scale_percent)
    root.bind("<Escape>", lambda e: root.destroy())
    root.bind("<Button-1>", lambda e: root.destroy())
    root.focus_force()
    root.mainloop()


class Shaker:
    """测量线程和窗口线程之间的开关：测量线程调 shake()，窗口线程每 16 ms 调一次 step()。"""

    def __init__(self, now=time.monotonic):
        self._now = now
        self._want, self._still = threading.Event(), threading.Event()
        self._still.set()
        self.t_still = None
        self.offset = 0

    def shake(self, seconds, sleep=time.sleep):
        """让画面晃 seconds 秒；返回停下并重画完成的时刻。在测量线程里调用。"""
        # 先置「要晃」再清「已停」：反过来的话，两句之间窗口线程会看到「不晃且未停」，提前走停下分支并置位 _still，
        # 结果 shake 在晃完后立刻拿到旧的 t_still
        self._want.set()
        self._still.clear()
        sleep(seconds)
        self._want.clear()
        self._still.wait(2)
        return self.t_still if self.t_still is not None else self._now()

    def step(self, move, redraw):
        """窗口线程每个节拍调用：晃动时把画布内容横移（8、16、24、0 像素循环）；该停时移回原位、重画、记下时刻。"""
        if self._want.is_set():
            new = (self.offset + 8) % 32
            move(new - self.offset)
            self.offset = new
        elif not self._still.is_set():
            move(-self.offset)
            self.offset = 0
            redraw()
            self.t_still = self._now()
            self._still.set()


def run_fidelity(virt, scale_percent, shaker, done):
    """测试图窗口，按 shaker 的指示晃动和停下；done() 为真时关窗返回，按 Esc 也返回。必须在主线程里调用。"""
    import tkinter as tk
    root, cv = _build_chart(tk, virt, scale_percent)

    def tick():
        if done():
            root.destroy()
            return
        shaker.step(lambda dx: cv.move("all", dx, 0), root.update_idletasks)
        root.after(16, tick)

    root.bind("<Escape>", lambda e: root.destroy())
    root.after(16, tick)
    root.mainloop()


def run_flips(virt, on_flip, done, now_us):
    """在虚拟屏上全屏黑白翻转，间隔随机 300~700 ms；每次翻转画完后调用 on_flip(时刻, 是否翻成白)。

    done() 返回真时关窗返回；按 Esc 也返回。必须在主线程里调用。
    Windows 上用 timeBeginPeriod(1) 把系统定时器精度提到 1 ms，退出时还原（同 run_timer）。
    """
    import tkinter as tk
    winmm = None
    try:
        import ctypes
        winmm = ctypes.windll.winmm
        winmm.timeBeginPeriod(1)
    except (ImportError, AttributeError, OSError):
        winmm = None  # 非 Windows
    try:
        _flip_loop(tk, virt, on_flip, done, now_us)
    finally:
        if winmm is not None:
            winmm.timeEndPeriod(1)


def _flip_loop(tk, virt, on_flip, done, now_us):
    left, top, right, bottom = virt
    root = tk.Tk()
    _borderless(root, (left, top, right - left, bottom - top))
    root.configure(bg="black")
    white = [False]

    def flip():
        if done():
            root.destroy()
            return
        white[0] = not white[0]
        root.configure(bg="white" if white[0] else "black")
        root.update_idletasks()  # 立刻画出来；返回的时刻记作翻转时刻
        on_flip(now_us(), white[0])
        root.after(random.randint(300, 700), flip)

    root.bind("<Escape>", lambda e: root.destroy())
    root.after(1000, flip)
    root.mainloop()
