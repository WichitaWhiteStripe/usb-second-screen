"""编码参数的离线筛选（规格 6.4）：同一段无损参考片段，用每组候选参数各编一遍，算亮度 PSNR、帧大小、编码速度；
再用清晰度测试图各编一小段，量 1 像素线对的对比度。另有 probe_paths：逐条试截屏到编码器的转色路径（video.CAPTURES）能不能跑、颜色对不对、占多少 CPU。
只调 ffmpeg / ffprobe，不截屏、不连 iPad。

参考片段的约定（录制方法见里程碑 2 计划任务 13）：0～5 秒滚动，5～10 秒静止文字，10～15 秒拖窗口，15～20 秒放视频。
各段的实际起止和约定会差零点几秒，所以统计时每段掐头去尾（SEGMENTS）；「停下」的那一帧从参考片段里找（still_start），不按整 5 秒算。
PSNR 是按帧序号一一对的：码流、PSNR 记录、参考片段三者帧数必须相等，不等就不出数（参考片段截屏时可能漏帧，编码时不许补帧）。
"""
import os
import re
import subprocess
import time

from . import measure_ui, quality, video

# 各段统计用的时间范围（秒）：每段掐头去尾至少 0.5 秒的保护带，段与段交界处的画面不算进任何一段
SEGMENTS = [("滚动", 0.5, 3.5), ("静止", 5.5, 9.5), ("拖窗口", 10.5, 14.5), ("视频", 17, 20)]
SETTLE_AT_S = 5      # 找不到静止起点时的退路：当作运动在第 5 秒停下，从这里数「几帧之后亮度 PSNR ≥ 40 dB」
STILL_RUN_S = 0.25   # 连续这么久画面一点不变才算停下了（截屏补的重复帧、滚动中的短停顿只有一两帧）
CHART_SECONDS = 2

_BASE = ["-usage", "ultralowlatency", "-rc", "cbr", "-b:v", "15M", "-maxrate", "20M"]
_HIGH = _BASE + ["-profile:v", "high"]
# 每组都另加 -frame_skipping 0 -filler_data 0（跳帧会让帧序号对不上；填充数据白占带宽）
CANDIDATES = {
    "base": _BASE,                                   # 里程碑 1 的参数（Main 档）
    "high": _HIGH,
    "high_cavlc": _HIGH + ["-coder", "cavlc"],
    "high_quality": _HIGH + ["-quality", "quality"],
    "llhq": ["-usage", "lowlatency_high_quality", "-profile:v", "high", "-rc", "cbr", "-b:v", "15M", "-maxrate", "20M"],
    "vbr_latency": ["-usage", "ultralowlatency", "-profile:v", "high", "-rc", "vbr_latency", "-b:v", "15M", "-maxrate", "20M"],
    "qvbr22": ["-usage", "ultralowlatency", "-profile:v", "high", "-rc", "qvbr", "-qvbr_quality_level", "22",
               "-b:v", "15M", "-maxrate", "20M"],
    "hqcbr": ["-usage", "ultralowlatency", "-profile:v", "high", "-rc", "hqcbr", "-b:v", "15M", "-maxrate", "20M"],
    "high_hrd_au": _HIGH + ["-enforce_hrd", "1", "-max_au_size", "400000"],   # 单帧上限 400000 比特 = 50 KB
    "high_vbaq": _HIGH + ["-vbaq", "1"],
    "high_10m": ["-usage", "ultralowlatency", "-profile:v", "high", "-rc", "cbr", "-b:v", "10M", "-maxrate", "15M"],
    "base_preanalysis": _BASE + ["-preanalysis", "1"],      # 显式打开预分析（未核实项 17：默认值到底开没开）
    "high_25m": ["-usage", "ultralowlatency", "-profile:v", "high", "-rc", "cbr", "-b:v", "25M", "-maxrate", "30M"],
}
_ALWAYS = ["-frame_skipping", "0", "-filler_data", "0"]


def encode_cmd(ffmpeg, input_args, capture, enc_args, out_path):
    """用和实际截屏同一条转色路径（连同它的色彩标记），把文件输入编成 .h264。input_args 是 -i 及其前面的输入选项。"""
    # -fps_mode passthrough：输入有几帧就出几帧。不加的话 ffmpeg 对裸 h264 输出按固定帧率补帧
    # （参考片段截屏漏帧时 592 帧会被补成 600 帧），PSNR 按序号对就错位了
    # 显卡内的路径（vpp）要先建设备：它的 pre 参数是全局选项，放在输入之前
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *video.CAPTURES[capture].pre, *input_args,
            "-vf", video.file_filter(capture),
            "-fps_mode", "passthrough", *video.encode_args(enc_args=enc_args + _ALWAYS, capture=capture), out_path]


def _abs(program):
    """带目录的程序路径换成绝对路径（下面有的命令要换工作目录跑）；光一个名字的留给系统去 PATH 里找。"""
    return os.path.abspath(program) if os.path.dirname(program) else program


_COLORSPACE = {"bt709": "bt709", "bt601": "bt470bg"}   # setparams 的矩阵名；只改标签、不换算，和 [ref] 支路的标签一致，滤镜图里就不会自动插 scale


def psnr_cmd(ffmpeg, encoded, ref, fps, matrix, full, stats_name):
    """编码结果对参考片段逐帧算 PSNR。参考片段按码流实际用的矩阵和范围转成 4:2:0 再比，否则亮度本身就对不上。

    stats_name 是相对文件名（调用方把工作目录设到输出目录）：Windows 盘符里的冒号在滤镜参数里要转义，绕开它。
    """
    graph = (f"[0:v]settb=1/{fps},setpts=N,setparams=colorspace={_COLORSPACE[matrix]}:range={'pc' if full else 'tv'}[enc];"
             f"[1:v]settb=1/{fps},setpts=N,scale=out_color_matrix={matrix}:out_range={'full' if full else 'limited'},"
             f"format=yuv420p[ref];[enc][ref]psnr=stats_file={stats_name}")
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-r", str(fps), "-i", encoded, "-i", ref,
            "-lavfi", graph, "-f", "null", "-"]


def sizes_cmd(ffprobe, encoded):
    return [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "packet=size", "-of", "csv=p=0", encoded]


def ref_frames_cmd(ffprobe, ref):
    """数参考片段的帧数（数包，不解码）。输出是一个数。"""
    return [ffprobe, "-v", "error", "-select_streams", "v:0", "-count_packets",
            "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", ref]


def framemd5_cmd(ffmpeg, ref):
    """参考片段每一帧解码后的 MD5（打到标准输出）：两帧的 MD5 相同就是画面逐像素相同。"""
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-i", ref, "-map", "0:v:0", "-f", "framemd5", "-"]


def parse_framemd5(text):
    """framemd5 的输出 → 每帧的 MD5 列表（每行最后一个逗号后面那一段；# 开头的是说明）。"""
    return [line.rsplit(",", 1)[1].strip() for line in text.splitlines()
            if "," in line and not line.lstrip().startswith("#")]


def still_start(hashes, fps):
    """静止画面的第一帧（运动停下的那一帧）的序号；找不到返回 None。

    从滚动段的统计终点（SEGMENTS[0] 的结束秒）往后找：第一个「它后面连续 STILL_RUN_S 秒的帧都和它一模一样」的帧。
    只看参考片段自己，和哪个候选、PSNR 多少都无关。
    """
    need, run = max(1, round(STILL_RUN_S * fps)), 0
    for i in range(max(1, int(SEGMENTS[0][2] * fps)), len(hashes)):
        run = run + 1 if hashes[i] == hashes[i - 1] else 0
        if run >= need:
            return i - need
    return None


def parse_sizes(text):
    return [int(line.strip().rstrip(",")) for line in text.splitlines() if line.strip().rstrip(",").isdigit()]


def last_frame_cmd(ffmpeg, encoded, index, out_path):
    """把第 index 帧（从 0 数）解成裸的 yuv420p：文件开头 宽×高 字节就是亮度平面。"""
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", encoded, "-vf", f"select=gte(n\\,{index})",
            "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "yuv420p", out_path]


def chart_metrics(y_plane, w, h, matrix, full):
    """测试图解码后的亮度平面 → 三块 1 像素图案的对比度，和图案区（上四分之一）的亮度 PSNR。"""
    regions = measure_ui.chart_regions(w, h)
    out = {}
    for key, axis in (("hlines", "rows"), ("vlines", "cols"), ("checker", "checker")):
        left, top, right, bottom = regions[key]
        rw, rh = (right - left) // 2 * 2, (bottom - top) // 2 * 2
        out[key] = round(quality.line_contrast(quality.crop(y_plane, w, left, top, rw, rh), rw, rh, axis, full), 3)
    _, _, bgra = quality.ppm_to_bgra(measure_ui.chart_ppm(w, h))
    top_h = regions["hlines"][3]
    src = quality.luma_plane(bgra[:w * top_h * 4], matrix, full)
    out["psnr"] = round(min(quality.psnr(src, y_plane[:w * top_h]), 100.0), 2)
    return out


HEADER = ("候选 | 编码帧率 | " + " | ".join(f"{n} PSNR 均值/最低" for n, _, _ in SEGMENTS)
          + " | 停下后几帧到 40 dB | 单帧最大 KB | 静止段码率 Mbps | 线对对比度 横/竖/棋盘 | 测试图 PSNR")


def format_row(name, r):
    seg = " | ".join(f"{r['segments'][n]['psnr_mean']}/{r['segments'][n]['psnr_min']}" for n, _, _ in SEGMENTS)
    c = r.get("chart") or {}
    return (f"{name} | {r['encode_fps']} | {seg} | {r['settle']} | {r['bytes_max_kb']} | "
            f"{r['segments']['静止']['mbps']} | {c.get('hlines')}/{c.get('vlines')}/{c.get('checker')} | {c.get('psnr')}")


def _chart_frame(run, ffmpeg, cin, capture, enc_args, cenc, craw, fps, want):
    """测试图编一小段、取最后一帧的前 want 字节。返回 (数据, None)；失败返回 (None, 原因)，不抛异常。"""
    r = run(encode_cmd(ffmpeg, cin, capture, enc_args, cenc), capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        return None, f"编码失败：{(r.stderr or '').strip()[-300:]}"
    r = run(last_frame_cmd(ffmpeg, cenc, CHART_SECONDS * fps - 1, craw), capture_output=True, text=True, errors="replace")
    if r.returncode != 0:
        return None, f"取帧失败：{(r.stderr or '').strip()[-300:]}"
    try:
        with open(craw, "rb") as f:
            data = f.read(want)
        os.remove(craw)
    except OSError as e:
        return None, f"取帧结果读不出：{e}"
    if len(data) != want:
        return None, f"取帧结果长度不对：要 {want} 字节，实际 {len(data)}（码流可能没有那么多帧）"
    return data, None


def screen(ffmpeg, ffprobe, ref, out_dir, fps, size, capture, matrix, full, names=None, run=subprocess.run, log=print):
    """跑一遍离线筛选，返回 {候选名: 结果字典}，同时逐行 log 出表格。

    某个候选编码失败或 PSNR 对比失败，就记下 ffmpeg 报错的末尾、跳过它。
    开头先数一次参考片段的帧数（数不出就整个不做），再从参考片段里找静止起点（找不到按 SETTLE_AT_S 算，表头里注明）。
    每个候选的码流帧数、PSNR 行数、参考帧数三者不相等时记「帧数对不上」并跳过：序号错位的 PSNR 没有意义。
    路径先都换成绝对路径：PSNR 那条命令要把工作目录换到输出目录里跑，相对路径到那里就找不到了。
    """
    ffmpeg, ffprobe, ref, out_dir = _abs(ffmpeg), _abs(ffprobe), os.path.abspath(ref), os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    w, h = size
    chart = os.path.join(out_dir, "chart.ppm")
    with open(chart, "wb") as f:
        f.write(measure_ui.chart_ppm(w, h))
    results = {}
    r = run(ref_frames_cmd(ffprobe, ref), capture_output=True, text=True, errors="replace")
    count = (r.stdout or "").strip().rstrip(",")
    if r.returncode != 0 or not count.isdigit():
        log(f"数不出参考片段的帧数，没法核对帧序号，不做筛选：{((r.stderr if r.returncode else r.stdout) or '').strip()[-300:]}")
        return results
    ref_frames = int(count)
    r = run(framemd5_cmd(ffmpeg, ref), capture_output=True, text=True, errors="replace")
    settle_at = still_start(parse_framemd5(r.stdout or ""), fps) if r.returncode == 0 else None
    if settle_at is None:
        settle_at = SETTLE_AT_S * fps
        log(HEADER + f"（没找到静止起点，按第 {SETTLE_AT_S} 秒算）")
    else:
        log(HEADER + f"（静止起点：参考片段第 {settle_at} 帧，{settle_at / fps:.2f} 秒）")
    for name in names or CANDIDATES:
        enc = os.path.join(out_dir, f"{name}.h264")
        t0 = time.monotonic()
        r = run(encode_cmd(ffmpeg, ["-i", ref], capture, CANDIDATES[name], enc), capture_output=True, text=True, errors="replace")
        took = time.monotonic() - t0
        if r.returncode != 0:
            log(f"{name} | 编码失败：{r.stderr.strip()[-300:]}")
            continue
        stats = f"{name}.psnr.log"
        r = run(psnr_cmd(ffmpeg, enc, ref, fps, matrix, full, stats), capture_output=True, text=True, errors="replace",
                cwd=out_dir)
        if r.returncode != 0:
            log(f"{name} | PSNR 对比失败：{(r.stderr or '').strip()[-300:]}")
            continue
        with open(os.path.join(out_dir, stats), encoding="utf-8", errors="replace") as f:
            values = quality.parse_psnr_stats(f)
        r = run(sizes_cmd(ffprobe, enc), capture_output=True, text=True, errors="replace")
        if r.returncode != 0:
            log(f"{name} | ffprobe 读帧大小失败：{(r.stderr or '').strip()[-300:]}")
            continue
        sizes = parse_sizes(r.stdout)
        if not len(sizes) == len(values) == ref_frames:
            log(f"{name} | 帧数对不上：码流 {len(sizes)}、PSNR {len(values)}、参考 {ref_frames}")
            continue
        res = {"encode_fps": round(len(sizes) / took, 1) if took > 0 else None,
               "segments": quality.segment_stats(values, sizes, fps, SEGMENTS),
               "settle": quality.settle_frames(values[:int(SEGMENTS[1][2] * fps)], settle_at),   # 只看静止段：后面拖窗口、放视频的跌落不算
               "bytes_max_kb": round(max(sizes) / 1024, 1) if sizes else None, "frames": len(sizes)}
        cenc, craw = os.path.join(out_dir, f"{name}.chart.h264"), os.path.join(out_dir, f"{name}.chart.yuv")
        cin = ["-loop", "1", "-framerate", str(fps), "-t", str(CHART_SECONDS), "-i", chart]
        data, why = _chart_frame(run, ffmpeg, cin, capture, CANDIDATES[name], cenc, craw, fps, w * h)
        if data is None:
            log(f"{name} | 测试图失败：{why}")
        else:
            res["chart"] = chart_metrics(data, w, h, matrix, full)
        results[name] = res
        log(format_row(name, res))
    return results


_BENCH = re.compile(r"bench: utime=([\d.]+)s stime=([\d.]+)s rtime=([\d.]+)s")
PROBE_SECONDS = 10


def bar_samples(yuv, w, h):
    """裸 yuv420p 的一帧 → 8 条色条中心的 (Y, Cb, Cr)。"""
    top, bottom = measure_ui.chart_regions(w, h)["bars"][1::2]
    cy, cw = (top + bottom) // 2, w // 2
    u0, v0 = w * h, w * h + cw * (h // 2)
    out = []
    for i in range(8):
        cx = i * (w // 8) + w // 16
        c = (cy // 2) * cw + cx // 2
        out.append((yuv[cy * w + cx], yuv[u0 + c], yuv[v0 + c]))
    return out


def _verdict(ranked):
    """classify_bars 的排序结果 → (最优偏差, 次优偏差, 判不出)。最优偏差大于 3，或与次优相差不到 3，就判不出。"""
    err, second = ranked[0][0], ranked[1][0]
    return err, second, err > 3 or second - err < 3


def probe_paths(ffmpeg, out_dir, fps, size, names=None, enc_args=None, run=subprocess.run, log=print, ffprobe=None):
    """逐条试 video.CAPTURES 里的转色路径，输入用测试图和 ffmpeg 自带的测试源（不截屏）。

    每条路径报：能不能跑（不能就贴 ffmpeg 报错的末尾）、码流实际的色彩矩阵和范围（从色条判别，同时报次优偏差；
    最优偏差大于 3 或与次优相差不到 3 就写「判不出」；路径带的色彩标记也写进码流，
    留下的 path-<名字>.h264 可以用 ffprobe 看标记读不读得到；给了 ffprobe 就顺带读 color_range，读到 pc（全范围）时行尾提醒）、
    1 像素线对的对比度、每帧占多少 CPU 毫秒（含生成测试源的开销，各路径相同，只用来互相比）。
    enc_args 不给就用 CANDIDATES["base"]（想试给编码器加色彩选项时用）。返回 {路径名: 结果字典或 None}。
    """
    enc = CANDIDATES["base"] if enc_args is None else enc_args
    ffmpeg, out_dir = _abs(ffmpeg), os.path.abspath(out_dir)
    ffprobe = _abs(ffprobe) if ffprobe else None
    os.makedirs(out_dir, exist_ok=True)
    w, h = size
    chart = os.path.join(out_dir, "chart.ppm")
    with open(chart, "wb") as f:
        f.write(measure_ui.chart_ppm(w, h))
    results = {}
    log("路径 | 能否用 | 色彩矩阵与范围（色条最大偏差，次优偏差） | 线对对比度 横/竖/棋盘 | 每帧 CPU ms")
    for name in names or video.CAPTURES:
        cenc, craw = os.path.join(out_dir, f"path-{name}.h264"), os.path.join(out_dir, f"path-{name}.yuv")
        cin = ["-loop", "1", "-framerate", str(fps), "-t", str(CHART_SECONDS), "-i", chart]
        # 注意：这里取的是整帧（含色度），长度 w*h*3//2；_chart_frame 校验长度
        yuv, why = _chart_frame(run, ffmpeg, cin, name, enc, cenc, craw, fps, w * h * 3 // 2)
        if yuv is None:
            results[name] = None
            log(f"{name} | 不能用：{why}")
            continue
        ranked = quality.classify_bars(bar_samples(yuv, w, h), measure_ui.BARS)
        err, matrix, full = ranked[0]
        _, second, unsure = _verdict(ranked)
        m = chart_metrics(yuv[:w * h], w, h, matrix, full)
        src = ["-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate={fps}", "-t", str(PROBE_SECONDS)]
        cmd = encode_cmd(ffmpeg, src, name, enc, os.path.join(out_dir, f"path-{name}-load.h264"))
        cmd[cmd.index("error")] = "info"   # -benchmark 的结果按 info 级别打印
        b = _BENCH.search(run(cmd[:1] + ["-benchmark"] + cmd[1:], capture_output=True, text=True, errors="replace").stderr or "")
        cpu = round((float(b.group(1)) + float(b.group(2))) * 1000 / (PROBE_SECONDS * fps), 2) if b else None
        rng = None
        note = ""
        if ffprobe:
            r = run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=color_range",
                     "-of", "csv=p=0", cenc], capture_output=True, text=True, errors="replace")
            rng = r.stdout.strip().rstrip(",") if r.returncode == 0 else None
            if rng == "pc":
                note = " | 色条判别不可信，以 iPad 回传为准"      # 码流标了全范围：色条判别的前提不成立
            elif r.returncode != 0:
                note = f" | ffprobe 读 color_range 失败：{(r.stderr or '').strip()[-120:]}"
        results[name] = {"matrix": matrix, "full": full, "bars_err": err, "second_err": second, "unsure": unsure,
                         "color_range": rng, "chart": m, "cpu_ms": cpu}
        verdict = (f"判不出（最优 {err}，次优 {second}；暂按 {matrix} {'全' if full else '有限'}范围）" if unsure
                   else f"{matrix} {'全' if full else '有限'}范围（{err}，次优 {second}）")
        log(f"{name} | 能用 | {verdict} | {m['hlines']}/{m['vlines']}/{m['checker']} | {cpu}{note}")
    return results
