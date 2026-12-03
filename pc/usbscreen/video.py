"""用 ffmpeg 截虚拟屏并硬件编码，按帧产出 H.264 Annex-B。"""
import collections
import glob
import json
import os
import re
import subprocess
import threading
import time

from .annexb import AccessUnitSplitter, nal_units

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


GOP = 1000000  # 不发周期关键帧：完整帧只在编码器（重）启动时出现。取值依据见 docs/notes/step2-m1-probe.md


def ffmpeg_cmd(ffmpeg, output_idx, fps=60, bitrate_m=15):
    # ddagrab 之后必须 hwdownload 转 NV12，直接给 h264_amf 会 SubmitInput error 18
    src = (f"ddagrab=output_idx={output_idx}:framerate={fps}:draw_mouse=0,"
           "hwdownload,format=bgra,format=nv12")
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
            "-f", "lavfi", "-i", src,
            "-c:v", "h264_amf", "-usage", "ultralowlatency", "-rc", "cbr",
            "-b:v", f"{bitrate_m}M", "-maxrate", f"{bitrate_m + 5}M", "-bf", "0", "-g", str(GOP),
            "-bsf:v", "dump_extra", "-flush_packets", "1", "-f", "h264", "pipe:1"]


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
        self._splitter = AccessUnitSplitter()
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
            yield from self._splitter.feed(chunk)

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
