"""用 ffmpeg 截虚拟屏并硬件编码，按帧产出 H.264 Annex-B。"""
import collections
import glob
import json
import os
import re
import subprocess
import sys
import threading
import time

from .annexb import AccessUnitSplitter, nal_units
from .flv import FlvError, FlvSplitter

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


GOP = 1000000  # 不发周期关键帧：完整帧只在编码器（重）启动时出现。取值依据见 docs/notes/step2-m1-probe.md


Mode = collections.namedtuple("Mode", "name width height fps scale")
# 两种模式（规格 7.2）：smooth 是 1600×1200 的 60 帧，native 是 iPad 原生 2048×1536，也是 60 帧
# （规格原定 30 帧；实测 iPad Air 1 能解原生 60 帧、电脑走 cpu709 路径出帧稳在 60，见 docs/notes/step2-m2-experiments.md 第 4 节）。
# scale 是这种模式配的 Windows 缩放：本次启动会切分辨率时，程序把虚拟屏的缩放一并设成它（display.ensure_scale）
MODES = {"smooth": Mode("smooth", 1600, 1200, 60, 150), "native": Mode("native", 2048, 1536, 60, 200)}

# 写进码流的色彩标记（BT.709、有限范围）。COLOR_TAG_MATRIX 只标范围和矩阵，不标原色和传递函数（灰阶对不上时的退路）
COLOR_TAG = ("h264_metadata=video_full_range_flag=0:colour_primaries=1:"
             "transfer_characteristics=1:matrix_coefficients=1")
COLOR_TAG_MATRIX = "h264_metadata=video_full_range_flag=0:matrix_coefficients=1"

# 截屏到编码器之间怎么走。每条路径自己带着三样，不能分开配：
#   tail  ddagrab 后面的滤镜；
#   color 画面配置消息里的 (色彩矩阵, 范围)：(1, 0) 是 BT.709 有限范围，(0, 0) 是「未指定」；
#   tag   写进码流的色彩标记（码流滤镜），None 表示不标。标记必须和这条路径实际转出来的颜色一致，标错比不标更糟。
#   pre   ffmpeg 输入之前要加的全局参数（显卡内的滤镜要先建好设备）；
#   fps_mode  ffmpeg 的帧同步方式。None 是 ffmpeg 对裸码流输出的默认（按固定帧率补帧、丢帧）；
#             "passthrough" 是截到几帧就编几帧，不补不丢。
Capture = collections.namedtuple("Capture", "tail color tag pre fps_mode", defaults=((), None))
CAPTURES = {
    # 第 1 步起一直在用：swscale 默认转成 BT.601 有限范围，协议里没有 601 的取值，所以不标
    "cpu": Capture("hwdownload,format=bgra,format=nv12", (0, 0), None),
    # 曾经的默认路径：放视频时出帧也稳在 60，颜色是标明的 BT.709（docs/notes/step2-m2-experiments.md 4.3、4.4）
    # 同样在 CPU 上转，但写明 BT.709 有限范围（实测色条偏差 0）。threads=4：转色分 4 个线程做，
    # 原生 60 帧放视频时 ffmpeg 从约 1.8 核降到约 1.2 核，出帧一样稳（docs/notes/step2-m2-experiments.md 4.3）
    "cpu709": Capture("hwdownload,format=bgra,scale=out_color_matrix=bt709:out_range=limited:threads=4,format=nv12",
                      (1, 0), COLOR_TAG),
    # BGRA 直接给 h264_amf，转色在 AMF 里（显卡上）做，静止和轻负载时每帧 CPU 约为 cpu709 的一半。
    # 实测 AMF 转成的是 BT.709 有限范围，却在码流里自标成全范围，而且不理 -color_range 那几个参数：
    # 所以必须带完整的 COLOR_TAG 把错标覆盖掉（docs/notes/step2-m2-probe.md 末两节）；
    # 带标记后 iPad 回传色条偏差 1，截图色条每通道差 ≤ 3、灰阶每级差 ≤ 1（docs/notes/step2-m2-experiments.md 3.2）。
    # 不是默认：放视频时集成显卡 3D 引擎被占满，bgra 掉帧（原生 60 帧时每秒只出 24～53 帧，见 experiments 4.3）。
    # 留作可选（--capture bgra），不放视频、想省 CPU 时用
    "bgra": Capture("hwdownload,format=bgra", (1, 0), COLOR_TAG),
    # 画面不出显存：ddagrab 的显卡帧直接交给 AMF 的转色滤镜（vpp_amf）转成 NV12，再给 h264_amf。
    # 不下载到内存、不在 CPU 上转色。主控实测（2048×1536，-fps_mode passthrough）：静止每秒 60 张真实新画面、
    # 间隔中位 15.6 ms，浏览器放视频时仍是 60 张；ffmpeg 约 0.3 核。同样条件下 cpu709 只有 35～39 张，
    # 现在看到的「60 帧」有一半是 ffmpeg 按固定帧率补出来的重复帧（docs/notes/step2-m3-experiments.md 第 1 节）。
    # 所以这条路径必须配 passthrough：补帧会把均匀的帧重新挤成一对一对。
    # 滤镜里写明 BT.709 有限范围，码流照 cpu709 的办法打标记；实际转出来是不是这样由颜色关卡核（同一份记录第 2 节）
    "vpp": Capture("vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio", (1, 0), COLOR_TAG,
                   ("-init_hw_device", "d3d11va=dx", "-filter_hw_device", "dx"), "passthrough"),
}
# 默认的截屏路径：放视频时 ffmpeg 约 0.1 核（cpu709 为 1.1～1.7 核）；翻转→显示中位不高于 cpu709；颜色关卡通过
# （docs/notes/step2-m3-experiments.md 第 2.1、5.1 节）
CAPTURE = "vpp"
# 默认的编码参数，两种模式共用：High 档 CBR 25 Mbps，即离线筛选里的 high_25m 加上不跳帧、不填充
# （和 offline.CANDIDATES["high_25m"] + offline._ALWAYS 相同，有测试盯着）。
# 上机复测原生 60 帧：翻转→提交显示中位 89.4 ms（15 Mbps 的 base 是 113.6 ms），停下 0.5 s 正文 PSNR 59.64 dB；
# qvbr、hqcbr 码控会让编码输出多晚约 400 ms，不可用（docs/notes/step2-m2-experiments.md 第 6 节）。
# 设成 None 时退回 encode_args 里按 bitrate_m 拼的那一组（里程碑 1 的 15 Mbps）
ENC_ARGS = ["-usage", "ultralowlatency", "-profile:v", "high", "-rc", "cbr", "-b:v", "25M", "-maxrate", "30M",
            "-frame_skipping", "0", "-filler_data", "0",
            # 翻转→显示中位 89.2/89.7 ms，不加是 93.4/98.0；95% 约 103 对 120（docs/notes/step2-m3-experiments.md 第 5.2 节）
            "-async_depth", "1", "-latency", "1"]


# ffmpeg 输出用哪种封装。"h264" 是裸 Annex-B：一帧收没收完要等下一帧的开头出现才知道，每帧多等一个帧间隔。
# "flv" 每帧自带长度，读够就交（flv.FlvSplitter）；发给 iPad 的内容不变。
# 封装还影响 ffmpeg 补不补帧，见 sync_args。
CONTAINERS = ("h264", "flv")
# 默认 flv：每帧早一个帧间隔，翻转→显示中位 vpp+flv 94.8/95.0 ms，vpp+h264 112.1/107.2 ms
# （docs/notes/step2-m3-experiments.md 第 3、5.1 节）
CONTAINER = "flv"


def path_color(capture=None):
    """这条截屏路径的 (色彩矩阵, 范围)，填进画面配置消息。"""
    return CAPTURES[CAPTURE if capture is None else capture].color


def capture_args(capture, output_idx, fps):
    """截屏那一段的命令行参数。"""
    c = CAPTURES[capture]
    graph = f"ddagrab=output_idx={output_idx}:framerate={fps}:draw_mouse=0," + c.tail
    return ["-fflags", "nobuffer", *c.pre, "-f", "lavfi", "-i", graph]


def sync_args(capture, container="h264"):
    """这条路径的帧同步参数（输出选项，放在 -c:v 之前）；用 ffmpeg 默认时是空表。

    路径自己没指定时，裸码流不写（ffmpeg 对它默认按固定帧率补帧）；FLV 要显式写 cfr：
    ffmpeg 对 FLV 默认不补帧（同一个输入，-f h264 出 119 帧其中 59 帧是补的，-f flv 只出 60 帧），
    不写的话 cpu709 这类出不满 60 张的路径一换封装，iPad 收到的帧数就掉一半。
    """
    mode = CAPTURES[capture].fps_mode or ("cfr" if container == "flv" else None)
    return ["-fps_mode", mode] if mode else []


def file_filter(capture):
    """同一条转色路径用在文件或测试源输入上时 -vf 的值（不截屏；探测和离线筛选用）。"""
    tail = CAPTURES[capture].tail
    if tail.startswith("hwdownload,"):
        return tail.replace("hwdownload,", "", 1)
    return "format=bgra,hwupload," + tail   # 显卡内的路径：文件输入先上传成显卡帧（要配这条路径的 pre 参数）


def encode_args(bitrate_m=15, enc_args=None, capture=None, container="h264"):
    """编码器那一段的命令行参数（从 -c:v 到 -f h264，不含输出），截屏和离线筛选共用。色彩标记跟着截屏路径走。给了 enc_args（或模块默认的 ENC_ARGS 不是 None，现在就是这样）时整段替换码控参数（含 -usage），bitrate_m 不再生效。

    container="flv" 时结尾是 -f flv：参数集由 FLV 自己的参数集 tag 带，不再加 dump_extra；
    离线筛选要的是能直接解码的文件，一直用默认的 "h264"。
    """
    if container not in CONTAINERS:
        raise ValueError(f"不认识的封装 {container!r}")
    enc_args = ENC_ARGS if enc_args is None else enc_args
    if enc_args is None:
        enc_args = ["-usage", "ultralowlatency", "-rc", "cbr", "-b:v", f"{bitrate_m}M", "-maxrate", f"{bitrate_m + 5}M"]
    tag = CAPTURES[CAPTURE if capture is None else capture].tag
    bsf = ",".join(x for x in (tag, "dump_extra" if container == "h264" else None) if x)
    # no_duration_filesize：管道不能回头改文件头，不让 FLV 在结束时去补时长和文件大小（否则退出时多一条警告）
    out = ["-flush_packets", "1", *(["-flvflags", "no_duration_filesize"] if container == "flv" else []), "-f", container]
    return ["-c:v", "h264_amf", *enc_args, "-bf", "0", "-g", str(GOP), *(["-bsf:v", bsf] if bsf else []), *out]


def ffmpeg_cmd(ffmpeg, output_idx, fps=60, bitrate_m=15, capture=None, enc_args=None, container=None):
    # ddagrab 之后必须 hwdownload：显卡帧直接给 h264_amf 在这个 ffmpeg 上不通（SubmitInput error 18，见 step2-m2-probe.md）
    # 例外是 vpp 路径：显卡帧先过 vpp_amf，出来的是 AMF 自己的帧，h264_amf 收
    # 不指定 capture 时走 CAPTURE（现在是 cpu709）：转色放在 CPU 上，不和浏览器、桌面合成抢显卡，放视频时不掉帧
    capture = CAPTURE if capture is None else capture
    container = CONTAINER if container is None else container
    return [ffmpeg, "-hide_banner", "-loglevel", "error", *capture_args(capture, output_idx, fps),
            *sync_args(capture, container), *encode_args(bitrate_m, enc_args, capture, container), "pipe:1"]


def parse_resolution(log):
    m = re.search(r"Video: \w+, d3d11, (\d{3,5})x(\d{3,5})", log)
    return (int(m.group(1)), int(m.group(2))) if m else None


def find_output(ffmpeg, width, height):
    """逐个试 output_idx 0~7，返回分辨率匹配的那个。"""
    for out in range(8):
        try:
            r = subprocess.run([ffmpeg, "-hide_banner", "-f", "lavfi", "-i",
                                f"ddagrab=output_idx={out}:framerate=1",
                                "-frames:v", "1", "-f", "null", "-"],
                               capture_output=True, text=True, errors="replace",
                               creationflags=_NO_WINDOW, timeout=10)
        except subprocess.TimeoutExpired:
            continue
        if parse_resolution(r.stderr) == (width, height):
            return out
    raise RuntimeError(f"找不到 {width}x{height} 的虚拟屏")


def split_frame(au):
    """一帧（Annex-B）→ (sps 或 None, pps 或 None, 片 NAL 列表, 是否含 IDR)。

    只留片（NAL 类型 1、5）发给 iPad；参数集单独走「画面配置」消息；其余 NAL（AUD、SEI）不发。
    """
    sps = pps = None
    slices, idr = [], False
    for nal in nal_units(au):
        t = nal[0] & 0x1F
        if t == 7:
            sps = nal
        elif t == 8:
            pps = nal
        elif t in (1, 5):
            slices.append(nal)
            idr = idr or t == 5
    return sps, pps, slices, idr


class StreamTap:
    """留存最近 2 秒发出的码流；iPad 报解码错误时写盘供复现，最多保留 MAX_DUMPS 份。

    directory 为 None 时什么都不做。record=True 时另把当前世代的完整码流写到
    directory/epoch-current.h264（每个世代覆盖一次），写盘时改名为同名的 -full.h264，可以直接用 ffmpeg 解码验证。
    record 模式下 dump 之后本世代剩余的帧不再记录（等下一个 start_epoch）。
    磁盘操作失败（目录不可写、磁盘满）不向调用方抛：dump 返回 None，record 停止本世代记录，环形缓存照常。
    """

    KEEP_US = 2_000_000
    MAX_DUMPS = 5

    def __init__(self, directory=None, record=False):
        self.directory, self.record = directory, record and directory is not None
        self._lock = threading.Lock()
        self._ring = collections.deque()  # (seq, t_out, 一帧的原始字节)
        self._head = None                 # 本世代第一帧（含参数集和 IDR）
        self._file = None

    def _current(self):
        return os.path.join(self.directory, "epoch-current.h264")

    def start_epoch(self):
        with self._lock:
            self._ring.clear()
            self._head = None
            self._close_file()
            if self.record:
                try:
                    os.makedirs(self.directory, exist_ok=True)
                    self._file = open(self._current(), "wb")
                except OSError:
                    self._file = None

    def _close_file(self):
        if self._file is not None:
            try:
                self._file.close()
            except OSError:
                pass
            self._file = None

    def add(self, seq, t_out, au):
        if self.directory is None:
            return
        with self._lock:
            if self._head is None:
                self._head = au
            self._ring.append((seq, t_out, au))
            while t_out - self._ring[0][1] > self.KEEP_US:
                self._ring.popleft()
            if self._file is not None:
                try:
                    self._file.write(au)
                except OSError:
                    self._close_file()

    def dump(self, tag):
        """写盘，返回 .h264 文件路径；没有可写的内容或写盘失败返回 None。tag 进文件名（如 e3-s1234-c-12909）。"""
        with self._lock:
            if self.directory is None or not self._ring:
                return None
            stem = os.path.join(self.directory, f"decode-error-{time.strftime('%Y%m%d-%H%M%S')}-{tag}")
            try:
                os.makedirs(self.directory, exist_ok=True)
                frames = list(self._ring)
                with open(stem + ".h264", "wb") as f:
                    if frames[0][2] is not self._head:
                        f.write(self._head)
                    for _, _, au in frames:
                        f.write(au)
                with open(stem + ".json", "w", encoding="utf-8") as f:
                    json.dump({"note": "h264 文件 = 本世代第一帧 + 最近 2 秒的帧；frames 每项是 [seq, t_out 微秒, 字节数]",
                               "frames": [[seq, t, len(au)] for seq, t, au in frames]}, f)
                if self._file is not None:
                    self._close_file()
                    os.replace(self._current(), stem + "-full.h264")
            except OSError:
                self._remove(stem)
                return None
            self._prune()
            return stem + ".h264"

    @staticmethod
    def _remove(stem):
        for ext in (".h264", ".json", "-full.h264"):
            try:
                os.remove(stem + ext)
            except OSError:
                pass

    def _prune(self):
        def key(path):
            try:
                return os.path.getmtime(path), path
            except OSError:
                return 0, path
        jsons = glob.glob(os.path.join(glob.escape(self.directory), "decode-error-*.json"))
        for j in sorted(jsons, key=key)[:-self.MAX_DUMPS]:
            self._remove(j[:-5])

    def close(self):
        with self._lock:
            self._close_file()


class VideoSource:
    def __init__(self, cmd):
        self._p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   bufsize=0, creationflags=_NO_WINDOW)
        # 命令以 -f flv <输出> 结尾就按 FLV 拆帧，否则按裸 Annex-B；两种拆出来的都是 Annex-B 的一帧
        self._splitter = FlvSplitter() if list(cmd[-3:-1]) == ["-f", "flv"] else AccessUnitSplitter()
        self._err = collections.deque(maxlen=50)
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _drain_stderr(self):
        try:
            for line in iter(self._p.stderr.readline, b""):
                self._err.append(line.decode("utf-8", "replace").rstrip())
        except (ValueError, OSError):
            pass

    @property
    def returncode(self):
        return self._p.poll()

    def stderr_tail(self):
        return "\n".join(self._err)

    def frames(self):
        while True:
            try:
                chunk = self._p.stdout.read(1 << 20)
            except (ValueError, OSError):
                chunk = b""
            if not chunk:
                yield from self._splitter.flush()
                return
            try:
                frames = self._splitter.feed(chunk)
            except FlvError as e:  # 流对不上：当作画面源结束（原因进错误输出的末尾），由会话照「自行结束」重来
                self._err.append(f"ffmpeg 的输出不是预期的 FLV：{e}")
                return
            yield from frames

    def close(self):
        try:
            self._p.kill()
        except OSError:
            pass
        self._p.wait()
        for f in (self._p.stdout, self._p.stderr):
            try:
                f.close()
            except (ValueError, OSError):
                pass


SPIN_S = 0.002  # 回放：粗等到截止前这么久，剩下的用短自旋补齐（Windows 的睡眠粒度太粗）


def _winmm():
    """Windows 的 winmm（调系统时钟粒度用）；别的平台返回 None。"""
    if sys.platform != "win32":
        return None
    import ctypes
    return ctypes.windll.winmm


def load_frames(path):
    """读 Annex-B 文件切成帧表。第一帧必须带 SPS、PPS 和 IDR，否则 ValueError。"""
    with open(path, "rb") as f:
        data = f.read()
    splitter = AccessUnitSplitter()
    frames = list(splitter.feed(data)) + list(splitter.flush())
    if not frames:
        raise ValueError(f"{path} 里没有切出任何一帧")
    sps, pps, _, idr = split_frame(frames[0])
    if sps is None or pps is None or not idr:
        raise ValueError(f"{path} 的第一帧要同时带 SPS、PPS 和 IDR（编码时加 -bsf:v dump_extra，并从关键帧起头）")
    return frames


class FileSource:
    """回放预先编码好的 Annex-B 文件：按 fps 的节奏一帧一帧交出，到头从头再来（解码余量实验用）。

    接口和 VideoSource 一样（frames / close / returncode / stderr_tail）。文件整个读进内存，别给太大的（30 秒约 60 MB）。
    文件的第一帧必须带参数集和完整帧（编码时加 -bsf:v dump_extra）；每圈开头都是这个完整帧。
    loop=False 时放完一遍就结束，returncode 为 0。
    frames：已经切好的帧表（多个世代共用，不重复读文件）；gaps：给了就把实际发帧间隔（毫秒）追加进去。
    clock / wait：时钟和可被 close 打断的等待（测试注入；wait(秒) 返回 True 表示被叫停）。
    第 n 帧的截止时刻永远是 t0 + n/fps（跨圈不重置）；落后了不等、不追加延迟，一路追到赶上。
    """

    def __init__(self, path, fps, loop=True, *, frames=None, gaps=None, clock=time.perf_counter, wait=None):
        self._frames = frames if frames is not None else load_frames(path)
        self.fps, self.loop, self.gaps = fps, loop, gaps
        self.returncode = None
        self._stop = threading.Event()
        self._clock = clock
        self._wait = wait or self._stop.wait

    def _until(self, deadline):
        """等到 deadline；被 close 叫停返回 False。"""
        coarse = deadline - self._clock() - SPIN_S
        if coarse > 0 and self._wait(coarse):
            return False
        while self._clock() < deadline:
            if self._stop.is_set():
                return False
        return not self._stop.is_set()

    def frames(self):
        winmm = _winmm()
        if winmm is not None:
            winmm.timeBeginPeriod(1)
        try:
            t0, n, last = self._clock(), 0, None
            while True:
                for au in self._frames:
                    if not self._until(t0 + n / self.fps):
                        return
                    now = self._clock()
                    if last is not None and self.gaps is not None:
                        self.gaps.append((now - last) * 1000)
                    last = now
                    yield au
                    n += 1
                if not self.loop:
                    self.returncode = 0
                    return
        finally:
            if winmm is not None:
                winmm.timeEndPeriod(1)

    def stderr_tail(self):
        return ""

    def close(self):
        self._stop.set()
