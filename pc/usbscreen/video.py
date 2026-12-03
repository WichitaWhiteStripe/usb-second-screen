"""用 ffmpeg 截虚拟屏并硬件编码，按帧产出 H.264 Annex-B。"""
import collections
import re
import subprocess
import threading

from .annexb import AccessUnitSplitter

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ffmpeg_cmd(ffmpeg, output_idx, fps=60, bitrate_m=15):
    # ddagrab 之后必须 hwdownload 转 NV12，直接给 h264_amf 会 SubmitInput error 18
    src = (f"ddagrab=output_idx={output_idx}:framerate={fps}:draw_mouse=0,"
           "hwdownload,format=bgra,format=nv12")
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
            "-f", "lavfi", "-i", src,
            "-c:v", "h264_amf", "-usage", "ultralowlatency", "-rc", "cbr",
            "-b:v", f"{bitrate_m}M", "-maxrate", f"{bitrate_m + 5}M", "-bf", "0", "-g", str(fps * 10),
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
