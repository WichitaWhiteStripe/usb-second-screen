"""清晰度的带内测量（规格 4.3「回传一块」）：让 iPad 把解码后的一块像素原样发回，和电脑上同一块的原图比。

流程（measure fidelity）：虚拟屏上全屏显示测试图 → 晃动 1 秒（制造运动）→ 停下 → 停下后按 OFFSETS 的时刻各回传一次
正文块算亮度 PSNR（看停下后多久补清楚）→ 最后回传三块 1 像素图案和色条，算对比度、判别色彩矩阵与范围。
纯计算在 quality.py；这里只管顺序、配对和出报告。
"""
import queue
import threading
import time

from . import measure_ui, protocol, quality

OFFSETS = (0.1, 0.2, 0.3, 0.5, 1.0, 2.0)  # 停下后这些时刻（秒）各量一次正文块
_NAMES = {("bt709", False): "bt709 有限", ("bt709", True): "bt709 全", ("bt601", False): "bt601 有限", ("bt601", True): "bt601 全"}
_COLOR_COMBO = {(0, 0): ("bt601", False), (1, 0): ("bt709", False), (1, 1): ("bt709", True)}  # 画面配置 (矩阵, 范围) 对应的实际假设


def _color_text(color):
    """画面配置里的 (色彩矩阵, 范围) 翻成文字：(0, 0) 是没标，编码器默认转成 601。"""
    m, r = tuple(color)
    return {(0, 0): "未标（按 601）", (1, 0): "BT.709 有限", (1, 1): "BT.709 全"}.get((m, r), f"({m}, {r})")


_FORMATS = {protocol.READBACK_NV12_VIDEO: "NV12 有限范围", protocol.READBACK_NV12_FULL: "NV12 全范围"}


def blocks(w, h):
    """要回传的几块，画面坐标 (x, y, 宽, 高)，都是偶数且不超过回传上限。"""
    r = measure_ui.chart_regions(w, h)
    side = min(256, (r["hlines"][2] - 32) // 2 * 2, (r["hlines"][3] - 32) // 2 * 2)
    out = {k: ((r[k][0] + 16) // 2 * 2, 16, side, side) for k in ("hlines", "vlines", "checker")}  # 宽度的四分之一可能是奇数
    out["text"] = (0, r["text"][1] // 2 * 2, min(512, w // 2 * 2), 256)
    bars_mid = (r["bars"][1] + r["bars"][3]) // 2 // 2 * 2
    out["bars"] = (0, bars_mid - 16, min(w // 2 * 2, protocol.READBACK_MAX_PIXELS // 32), 32)
    return out


def bar_centers(w, block_w):
    """色条那一块里，8 条色条各自中心的 x（块内坐标）；落在块外的不要。"""
    bar_w = w // 8
    return [(i, i * bar_w + bar_w // 2) for i in range(8) if i * bar_w + bar_w // 2 + 8 <= block_w]


class FidelityProbe:
    """会话里的测量探针：on_frame / on_block 由会话调用；run 在自己的线程里跑完整个流程。"""

    luma = False  # 告诉会话：不用开亮度探测

    def __init__(self, size, grab, color=(0, 0), offsets=OFFSETS, sleep=time.sleep, now=time.monotonic):
        self.size, self.grab, self.color, self.offsets = size, grab, color, offsets
        self._sleep, self._now = sleep, now
        self._send = None
        self._streaming = threading.Event()
        self._blocks = queue.Queue()
        self._frames = {}        # seq → (t_out, 离开电脑的时刻)
        self.ok = False          # 测量完整做完、至少收到过回传
        self.done = False
        self.lines = []          # 报告的各行
        self.result = {}         # 报告里的数字，验收和测试用

    # ---- 会话调用 ----
    def attach(self, send):
        self._send = send

    def on_frame(self, seq, t_out, size):
        self._frames[seq] = (t_out, self._now())  # 帧离开电脑的时刻（本探针的钟）；seq 每世代重编号，后来的覆盖先前的
        if len(self._frames) > 600:
            self._frames.pop(next(iter(self._frames)))
        self._streaming.set()

    def on_result(self, *args):  # 亮度探测结果：这个探针不用
        pass

    def on_block(self, epoch, seq, fmt, x, y, w, h, pixels):
        self._blocks.put((epoch, seq, fmt, (x, y, w, h), pixels))

    # ---- 测量 ----
    def fetch(self, rect, timeout=2.0):
        """请求回传 rect，等到这一块（按矩形配对，之前剩下的丢掉）；超时返回 None。
        返回 (世代, seq, 像素格式, 矩形, 像素, 发请求的时刻)。只收块、记时刻，不做计算（计算耗时会把后面的请求推迟）。"""
        while True:
            try:
                self._blocks.get_nowait()
            except queue.Empty:
                break
        t_req = self._now()
        self._send(protocol.pack_measure(protocol.MEASURE_READBACK, rect))
        end = time.monotonic() + timeout
        while True:
            try:
                b = self._blocks.get(timeout=max(0.0, end - time.monotonic()))
            except queue.Empty:
                return None
            if b[3] == tuple(rect):
                return b + (t_req,)

    def _source(self, virt, rect):
        x, y, w, h = rect
        return self.grab((virt[0] + x, virt[1] + y, virt[0] + x + w, virt[1] + y + h))

    def _text_psnr(self, planes, block):
        """正文块：四种（矩阵, 范围）假设下各自的亮度 PSNR；planes 是原图按四种假设换算好的亮度平面。"""
        _, _, _, (x, y, w, h), pixels = block[:5]
        y_plane, _ = quality.nv12_split(pixels, w, h)
        return {combo: round(min(quality.psnr(planes[combo], y_plane), 100.0), 2) for combo in quality.COMBOS}

    def _leave_ms(self, seq, t_still):
        """回传块对应的那一帧离开电脑的时刻，距停下多少毫秒；查不到这一帧返回 None。"""
        f = self._frames.get(seq)
        return None if f is None else round((f[1] - t_still) * 1000)

    def run(self, virt, shake, wait_stream=30.0):
        """virt：虚拟屏的桌面矩形。shake(秒)：让测试图晃这么久，返回停下并重画完成的时刻（self._now 的钟）。"""
        failed = True
        try:
            failed = not self._run(virt, shake, wait_stream)
        except Exception as e:  # 测量线程不能悄悄死掉：把原因写进报告
            self.lines.append(f"测量中断：{e!r}")
        finally:
            self.ok = not failed
            self.done = True

    def _run(self, virt, shake, wait_stream):
        """返回是否完整做完（没中断、收到过回传）。"""
        w, h = self.size
        want = blocks(w, h)
        if not self._streaming.wait(wait_stream):
            self.lines.append("测量中断：等不到画面（iPad 没连上或编码器没起来）")
            return False
        self._sleep(2.0)  # 首帧之后等编码器稳定、测试图画完
        # 原图自检：GDI 抓到的图案区应与测试图源图逐像素一致（验证抓图位置、缩放感知都对）
        _, _, chart = quality.ppm_to_bgra(measure_ui.chart_ppm(w, h))
        x, y, bw, bh = want["hlines"]
        expect = b"".join(chart[((y + r) * w + x) * 4:((y + r) * w + x + bw) * 4] for r in range(bh))
        got = self._source(virt, want["hlines"])
        self.result["source_ok"] = all(got[c::4] == expect[c::4] for c in range(3))  # 第 4 个字节不比
        self.lines.append(f"原图自检（抓到的图案区与测试图源图一致）：{'是' if self.result['source_ok'] else '否'}")
        src_before = self._source(virt, want["text"])  # 正文原图：晃之前抓一次、最后一个偏移之后再抓一次
        t_still = shake(1.0)
        got_blocks = []  # (标称偏移, 块)；循环里只收块，计算全放到后面，免得计算耗时推迟后面的请求
        for off in self.offsets:
            self._sleep(max(0.0, t_still + off - self._now()))
            got_blocks.append((off, self.fetch(want["text"])))
        src_after = self._source(virt, want["text"])
        contrast_blocks = {key: self.fetch(want[key]) for key in ("hlines", "vlines", "checker")}
        bars_block = self.fetch(want["bars"])
        stable = src_before == src_after
        self.result["text_stable"] = stable
        if not stable:
            self.lines.append("原图不稳定（晃动前后抓到的正文区不一致），以晃动前抓到的为准")
        planes = {combo: quality.luma_plane(src_before, *combo) for combo in quality.COMBOS}
        curve, actual, fmt, last = [], [], None, None
        for off, b in got_blocks:
            if b is None:
                self.lines.append(f"停下后 {off:g} s：没有收到回传")
                continue
            act = b[5] - t_still
            fmt, last = b[2], self._text_psnr(planes, b)
            value = max(last.values())  # 四种（矩阵, 范围）假设里最高的那个就是码流实际用的
            curve.append((off, value))
            actual.append((off, round(act, 3)))
            line = f"停下后 {off:g} s（实际 {act:.2f} s）：正文亮度 PSNR {value} dB（世代 {b[0]} seq {b[1]}）"
            if act - off > 0.05:
                line += "，超时"
            leave = self._leave_ms(b[1], t_still)
            if leave is not None:
                line += f"，该帧离开电脑距停下 {leave} ms"
            self.lines.append(line)
        self.result["curve"], self.result["format"], self.result["actual"] = curve, fmt, actual
        if last is None:
            return False
        self.result["text_psnr"] = last
        self.result["text_best"] = max(last, key=last.get)
        self.lines.insert(0, f"清晰度带内测量：{w}x{h}，iPad 回传格式 {_FORMATS.get(fmt, fmt)}，"
                             f"画面配置里的色彩 {_color_text(self.color)}")
        self.lines.append("停下 2 秒后：")
        self.lines.append("  正文亮度 PSNR（按四种假设换算原图）："
                          + " | ".join(f"{_NAMES[c]} {last[c]}" for c in quality.COMBOS) + " dB")
        contrast = {}
        for key, axis in (("hlines", "rows"), ("vlines", "cols"), ("checker", "checker")):
            b = contrast_blocks[key]
            if b is not None:
                yp, _ = quality.nv12_split(b[4], b[3][2], b[3][3])
                contrast[key] = round(quality.line_contrast(yp, b[3][2], b[3][3], axis, b[2] == protocol.READBACK_NV12_FULL), 3)
        self.result["contrast"] = contrast
        self.lines.append(f"  1 像素线对对比度：横线 {contrast.get('hlines')}，竖线 {contrast.get('vlines')}，"
                          f"棋盘格 {contrast.get('checker')}")
        b = bars_block
        if b is not None:
            bw, bh = b[3][2], b[3][3]
            yp, cp = quality.nv12_split(b[4], bw, bh)
            idx = bar_centers(w, bw)
            samples = [quality.patch_mean(yp, cp, bw, cx, bh // 2) for _, cx in idx]
            ranked = quality.classify_bars(samples, [measure_ui.BARS[i] for i, _ in idx])
            self.result["bars"] = ranked
            (e1, m1, f1), (e2, m2, f2) = ranked[0], ranked[1]
            self.lines.append(f"  色条：最接近 {_NAMES[(m1, f1)]}范围，最大偏差 {e1}（其次 {_NAMES[(m2, f2)]}范围，偏差 {e2}）")
            self._cross_check(last, (m1, f1), e2 - e1)
        return True

    def _cross_check(self, last, bars_combo, bars_gap):
        """正文最佳假设、色条判别、截屏路径配置三者对照，写进报告。"""
        text_best = self.result["text_best"]
        ambiguous = bars_gap < 3
        if ambiguous:
            self.lines.append(f"  色条判不出：最优与次优偏差只差 {bars_gap}（小于 3）")
        else:
            same = max(last.values()) == last[bars_combo]
            self.lines.append(f"  按色条判别的 {_NAMES[bars_combo]}算的正文 PSNR {last[bars_combo]} dB，"
                              f"与四种假设最大值{'是同一假设' if same else '不是同一假设'}")
        cfg = _COLOR_COMBO.get(tuple(self.color))
        views = {"正文最佳": text_best}
        if not ambiguous:
            views["色条"] = bars_combo
        if cfg is not None:
            views["配置"] = cfg
        if len(set(views.values())) > 1:
            self.lines.append("  不一致：" + "，".join(f"{k} {_NAMES[v]}" for k, v in views.items()))
        else:
            self.lines.append("  一致：" + "、".join(views) + f" 都是 {_NAMES[text_best]}")

    def report(self):
        note = "注：测试图只是横移几个像素，比真实滚动和拖窗口好编码，停下后的 PSNR 偏乐观；停下后多久补清楚以离线筛选里「停下后几帧到 40 dB」为准。"
        return "\n".join(self.lines + [note])
