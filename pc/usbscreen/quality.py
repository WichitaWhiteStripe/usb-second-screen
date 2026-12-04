"""清晰度和颜色的纯计算：RGB 转亮度/色度、亮度 PSNR、1 像素线对的对比度、色条判别、ffmpeg psnr 统计文件的解析。

只用标准库；平面都是 bytes，一行接一行、没有行间填充。
"""
import math
import re
import statistics

# (Kr, Kb)。Kg = 1 - Kr - Kb
_K = {"bt601": (0.299, 0.114), "bt709": (0.2126, 0.0722)}
COMBOS = [("bt709", False), ("bt709", True), ("bt601", False), ("bt601", True)]  # (矩阵, 是否全范围)


def ycbcr(r, g, b, matrix="bt709", full=False):
    """8 位 RGB → 8 位 (Y, Cb, Cr)，四舍五入。有限范围：Y 16~235，色度 16~240。"""
    kr, kb = _K[matrix]
    y = kr * r + (1 - kr - kb) * g + kb * b
    cb, cr = (b - y) / (2 * (1 - kb)), (r - y) / (2 * (1 - kr))
    if full:
        return round(y), min(255, round(128 + cb)), min(255, round(128 + cr))  # 纯色的色度会算到 255.5
    return round(16 + y * 219 / 255), round(128 + cb * 224 / 255), round(128 + cr * 224 / 255)


def luma_plane(bgra, matrix="bt709", full=False):
    """BGRA 像素（每像素 4 字节）→ 亮度平面。定点查表：每像素三次查表、一次移位。"""
    kr, kb = _K[matrix]
    scale, base = (65536, 0) if full else (65536 * 219 / 255, 16 * 65536)
    tr = [round(kr * v * scale) for v in range(256)]
    tg = [round((1 - kr - kb) * v * scale) for v in range(256)]
    tb = [round(kb * v * scale) for v in range(256)]
    half = base + 32768
    return bytes((tb[bgra[i]] + tg[bgra[i + 1]] + tr[bgra[i + 2]] + half) >> 16 for i in range(0, len(bgra) - 3, 4))


def ppm_to_bgra(ppm):
    """二进制 PPM（P6，最大值 255）→ (宽, 高, BGRA 字节)。"""
    magic, size, maxval, body = ppm.split(b"\n", 3)
    w, h = (int(v) for v in size.split())
    if magic != b"P6" or maxval != b"255" or len(body) != w * h * 3:
        raise ValueError("不是 255 级的二进制 PPM")
    out = bytearray(b"\xff") * (w * h * 4)
    out[0::4], out[1::4], out[2::4] = body[2::3], body[1::3], body[0::3]
    return w, h, bytes(out)


def psnr(a, b):
    """两个等长平面的 PSNR（dB，峰值 255）；完全相同返回 inf。"""
    if len(a) != len(b) or not a:
        raise ValueError(f"平面长度不一致或为空：{len(a)} / {len(b)}")
    se = sum((x - y) * (x - y) for x, y in zip(a, b))
    return math.inf if se == 0 else 10 * math.log10(255 * 255 * len(a) / se)


def crop(plane, width, x, y, w, h):
    """从宽 width 的平面里取矩形；越界（含负坐标）抛 ValueError。"""
    if width <= 0 or w < 0 or h < 0 or x < 0 or y < 0 or x + w > width or (y + h) * width > len(plane):
        raise ValueError(f"矩形越界：x={x} y={y} w={w} h={h}，平面宽 {width}、共 {len(plane)} 字节")
    return b"".join(plane[(y + r) * width + x:(y + r) * width + x + w] for r in range(h))


def line_contrast(plane, w, h, axis, full=False):
    """1 像素线对的对比度：亮线均值与暗线均值之差占满量程的比例（0~1）。w、h 必须是偶数。

    axis="rows"：横线（一行亮一行暗）；"cols"：竖线；"checker"：1 像素棋盘格。满量程：有限范围 219，全范围 255。
    """
    if axis not in ("rows", "cols", "checker"):
        raise ValueError(f"axis 只能是 rows、cols、checker：{axis!r}")
    if w <= 0 or h <= 0 or w % 2 or h % 2 or len(plane) != w * h:
        raise ValueError(f"平面大小不对：{w}x{h}，{len(plane)} 字节")
    a = b = 0
    for r in range(h):
        row = plane[r * w:(r + 1) * w]
        if axis == "rows":
            if r % 2:
                b += sum(row)
            else:
                a += sum(row)
        else:
            even, odd = sum(row[0::2]), sum(row[1::2])
            if axis == "checker" and r % 2:
                even, odd = odd, even
            a += even
            b += odd
    return abs(a - b) / (w * h // 2) / (255 if full else 219)


def classify_bars(samples, bars):
    """samples：各色条上量到的 (Y, Cb, Cr)；bars：对应的源 RGB。

    返回 [(最大偏差, 矩阵, 是否全范围), …]，偏差小的在前：第一项就是码流实际用的矩阵和范围。
    调用方要看 ranked[1][0]（次优误差）：最优与次优误差相等（或差得很小）时应视为判不出。
    samples 与 bars 长度不等或为空抛 ValueError。
    """
    if not samples or len(samples) != len(bars):
        raise ValueError(f"色条数量对不上：{len(samples)} 个样本、{len(bars)} 条色条")
    out = []
    for matrix, full in COMBOS:
        err = max(max(abs(m - e) for m, e in zip(s, ycbcr(*rgb, matrix, full))) for s, rgb in zip(samples, bars))
        out.append((err, matrix, full))
    return sorted(out)


def nv12_split(data, w, h):
    """NV12 块 → (亮度平面 w×h, 色度平面：每行 w 字节、h/2 行、Cb Cr 交替)。"""
    if w % 2 or h % 2 or len(data) != w * h * 3 // 2:
        raise ValueError(f"NV12 块大小不对：{w}x{h} 应为 {w * h * 3 // 2} 字节，实际 {len(data)}")
    return data[:w * h], data[w * h:]


def patch_mean(y_plane, c_plane, w, cx, cy, size=8):
    """以 (cx, cy) 为中心、边长 2*size 的方块里 (Y, Cb, Cr) 的均值（四舍五入）。cx、cy 向下取偶，size 用偶数。"""
    if size <= 0 or size % 2:
        raise ValueError(f"size 要是正偶数：{size}")
    cx, cy = cx // 2 * 2, cy // 2 * 2
    ys = crop(y_plane, w, cx - size, cy - size, 2 * size, 2 * size)
    cs = crop(c_plane, w, cx - size, (cy - size) // 2, 2 * size, size)
    return round(statistics.fmean(ys)), round(statistics.fmean(cs[0::2])), round(statistics.fmean(cs[1::2]))


_PSNR_Y = re.compile(r"\bpsnr_y:(inf|[0-9.]+)")


def parse_psnr_stats(lines):
    """ffmpeg psnr 滤镜 stats_file 的每一行 → 每帧的亮度 PSNR 列表（inf 记作 100.0）。"""
    out = []
    for line in lines:
        m = _PSNR_Y.search(line)
        if m:
            out.append(100.0 if m.group(1) == "inf" else float(m.group(1)))
    return out


def settle_frames(values, start, threshold=40.0):
    """从第 start 帧（运动停下的那一帧）起，过几帧之后亮度 PSNR 达到 threshold 并且此后不再掉下来。

    start 那一帧就达标返回 0；直到末尾都没稳住返回 None。
    """
    tail = values[int(start):]
    last_bad = max((i for i, v in enumerate(tail) if v < threshold), default=-1)
    return None if last_bad == len(tail) - 1 else last_bad + 1


def segment_stats(values, sizes, fps, segments):
    """按时间段汇总。segments：[(名字, 起始秒, 结束秒)]。

    返回 {名字: {psnr_mean, psnr_min, bytes_max, bytes_p95, mbps}}；某段没有数据时各项为 None。
    """
    out = {}
    for name, t0, t1 in segments:
        a, b = int(t0 * fps), int(t1 * fps)
        v, s = values[a:b], sorted(sizes[a:b])
        out[name] = {
            "psnr_mean": round(statistics.fmean(v), 2) if v else None,
            "psnr_min": round(min(v), 2) if v else None,
            "bytes_max": s[-1] if s else None,
            "bytes_p95": s[max(1, math.ceil(0.95 * len(s))) - 1] if s else None,
            "mbps": round(sum(s) * 8 * fps / len(s) / 1e6, 2) if s else None,
        }
    return out
