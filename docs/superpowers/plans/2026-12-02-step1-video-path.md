# 第 1 步「画面通路」实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** iPad 全屏显示 Windows 虚拟屏的实时画面（1600×1200、60 帧、AMD 硬件编码），鼠标单独传、收到就画。

**Architecture:** Windows 上 Python 主程序启动 ffmpeg（`ddagrab` 截虚拟屏、不截鼠标 → `h264_amf` 超低延迟编码 → 管道输出 Annex-B），按帧切开后经 usbmux 发给 iPad；同时用低级鼠标钩子发光标坐标。iPad App 异步硬件解码后用 `AVSampleBufferDisplayLayer` 全屏显示，光标坐标收到即在主线程更新红点图层。

**Tech Stack:** Windows 侧 Python 3.14（只用标准库）+ ffmpeg（gyan.dev release 构建）；iPad 侧 Swift 5、iOS 12.0、VideoToolbox、AVFoundation；GitHub Actions（macos-15）+ XcodeGen 编译；plumesign 签名安装。

**Spec:** `docs/superpowers/specs/2026-12-02-usb-second-screen-design.md`

## Global Constraints

- iPad 部署目标 iOS 12.0；设备 iPad Air 1（arm64），屏幕 2048×1536，60Hz。
- 画面分辨率 1600×1200、60 帧；码率约 15 Mbps、上限 20 Mbps；无 B 帧。
- 电脑端只用 Python 标准库；外部程序只有 `ffmpeg.exe`、`plumesign.exe`。
- 协议：`类型 u8 + 长度 u32 大端 + 内容`；本步用到的类型：1 光标位置、2 心跳（本步只回显）、4 画面、5 统计。
- iPad 监听端口 27100；usbmux 在 Windows 的 `127.0.0.1:27015`。
- 公开仓库：代码、文档、提交信息里不出现公司名、内网地址、个人路径和账号；提交作者用 GitHub noreply 邮箱。
- 不需要管理员权限的功能，一律不申请管理员权限。

## 文件结构

```
pc/
  usbscreen/
    __init__.py
    protocol.py     消息编解码：encode()、MessageReader
    annexb.py       Annex-B 增量切帧：AccessUnitSplitter
    usbmux.py       列设备、连 iPad 端口
    video.py        找虚拟屏输出序号、拼 ffmpeg 命令、VideoSource（读帧）
    cursor.py       低级鼠标钩子：回调 (x, y, visible)
    session.py      一次连接：转发画面与光标、读回 iPad 统计
    __main__.py     python -m usbscreen run / probe
  tests/
    __init__.py
    test_protocol.py
    test_annexb.py
    test_video_cmd.py
tools/
  fetch_ffmpeg.sh   在 WSL 里下载 ffmpeg 并校验 SHA256
docs/notes/
  ffmpeg-probe.md   第 1 个任务的实测记录
ios/
  project.yml
  Sources/
    App.swift          启动、全屏视频图层、光标图层、统计
    Server.swift       监听 27100，收发消息
    VideoDecoder.swift 异步硬件解码
.github/workflows/build-ios.yml
```

测试运行方式（Windows Python，在仓库根目录）：`python -m unittest discover -s pc/tests -t pc -v`

---

### Task 1: 获取 ffmpeg 并验证 ddagrab + h264_amf（风险探测）

**Files:**
- Create: `tools/fetch_ffmpeg.sh`
- Create: `docs/notes/ffmpeg-probe.md`

**Interfaces:**
- Produces: 安装目录 `bin/ffmpeg.exe`（不进 git）；`docs/notes/ffmpeg-probe.md` 写明虚拟屏对应的 `device_idx`/`output_idx` 和最终可用的编码参数，后续 Task 4 照抄。

- [ ] **Step 1: 写下载脚本**

```bash
#!/usr/bin/env bash
# 下载 gyan.dev 的 ffmpeg release essentials（Windows x64），校验官方 SHA256，解出 ffmpeg.exe 到 bin/
set -euo pipefail
DEST="${1:-bin}"
URL=https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip
TMP=$(mktemp -d)
curl -fsSL -o "$TMP/ff.zip" "$URL"
curl -fsSL -o "$TMP/ff.zip.sha256" "$URL.sha256"
echo "$(cat "$TMP/ff.zip.sha256" | tr -d '[:space:]')  $TMP/ff.zip" | sha256sum -c -
mkdir -p "$DEST"
unzip -j -o "$TMP/ff.zip" '*/bin/ffmpeg.exe' -d "$DEST"
sha256sum "$DEST/ffmpeg.exe"
rm -rf "$TMP"
```

- [ ] **Step 2: 运行并确认 `sha256sum -c` 输出 `OK`**

Run: `bash tools/fetch_ffmpeg.sh bin`
Expected: `ff.zip: OK`，最后一行打印 `bin/ffmpeg.exe` 的哈希。把 `bin/` 加进 `.gitignore`。

- [ ] **Step 3: 确认编码器和截屏滤镜存在**

Run（Windows）: `bin\ffmpeg.exe -hide_banner -encoders | findstr amf` 和 `bin\ffmpeg.exe -hide_banner -filters | findstr ddagrab`
Expected: 列出 `h264_amf`；列出 `ddagrab`。任一缺失，记录到 notes 并改用 libx264（见 Step 6）。

- [ ] **Step 4: 找到虚拟屏对应的输出序号**

对 `device_idx` 0~1、`output_idx` 0~3 逐个试抓 1 帧，看输出分辨率：

Run: `bin\ffmpeg.exe -hide_banner -f lavfi -i ddagrab=device_idx=0:output_idx=1:framerate=1 -frames:v 1 -f null -`
Expected: 日志里 `Stream #0:0: Video: d3d11 ... 1600x1200` 的那个组合就是虚拟屏；主屏是 1920x1080。把结果记进 notes。

- [ ] **Step 5: 编 30 秒，测实际帧率和编码速度**

Run（把 N、M 换成 Step 4 的结果）:
```
bin\ffmpeg.exe -hide_banner -f lavfi -i ddagrab=device_idx=N:output_idx=M:framerate=60:draw_mouse=0 -t 30 -c:v h264_amf -usage ultralowlatency -rc cbr -b:v 15M -maxrate 20M -bf 0 -g 600 -bsf:v dump_extra -f h264 probe.h264
```
期间在虚拟屏上拖动窗口。Expected: 结束时 `fps=` ≥ 58、`speed=` ≈ 1x，无报错；`probe.h264` 用 Python 的 `AccessUnitSplitter`（Task 2）或 ffprobe 数帧应约 1800 帧。

- [ ] **Step 6: 如 h264_amf 不可用，测软件编码作对照**

```
bin\ffmpeg.exe -hide_banner -f lavfi -i ddagrab=device_idx=N:output_idx=M:framerate=60:draw_mouse=0,hwdownload,format=bgra -t 30 -c:v libx264 -preset ultrafast -tune zerolatency -b:v 15M -bf 0 -g 600 -f h264 probe_sw.h264
```
同时用任务管理器记 CPU 占用。

- [ ] **Step 7: 写 `docs/notes/ffmpeg-probe.md` 并提交**

内容：ffmpeg 版本与 SHA256、`h264_amf`/`ddagrab` 是否可用、虚拟屏的 `device_idx`/`output_idx`、Step 5（及 Step 6）的帧率/速度/CPU、最终采用的命令行。

```bash
git add tools/fetch_ffmpeg.sh docs/notes/ffmpeg-probe.md .gitignore
git commit -m "Probe ffmpeg ddagrab + h264_amf on target PC"
```

**验收关口：** Step 5 达不到 58 帧且软件编码 CPU 也扛不住时，停下来向用户汇报，不进入后续任务。

---

### Task 2: 协议编解码与 Annex-B 切帧（纯逻辑，TDD）

**Files:**
- Create: `pc/usbscreen/__init__.py`（空）
- Create: `pc/tests/__init__.py`（空；`unittest discover -t pc` 要求测试目录是包）
- Create: `pc/usbscreen/protocol.py`
- Create: `pc/usbscreen/annexb.py`
- Test: `pc/tests/test_protocol.py`, `pc/tests/test_annexb.py`

**Interfaces:**
- Produces:
  - `protocol.encode(mtype: int, payload: bytes = b"") -> bytes`
  - `protocol.MessageReader().feed(data: bytes) -> list[tuple[int, bytes]]`
  - `protocol.cursor_payload(x: float, y: float, visible: bool) -> bytes`
  - 常量 `CURSOR=1, PING=2, VIDEO=4, STATS=5`
  - `annexb.AccessUnitSplitter().feed(data: bytes) -> list[bytes]`；`flush() -> list[bytes]`

- [ ] **Step 1: 写失败的测试**

`pc/tests/test_protocol.py`：
```python
import struct
import unittest
from usbscreen import protocol as p


class ProtocolTest(unittest.TestCase):
    def test_encode_header(self):
        self.assertEqual(p.encode(p.VIDEO, b"abc"), b"\x04\x00\x00\x00\x03abc")

    def test_reader_handles_split_and_merged_chunks(self):
        stream = p.encode(p.STATS, b"{}") + p.encode(p.PING, b"12345678")
        r = p.MessageReader()
        self.assertEqual(r.feed(stream[:3]), [])
        self.assertEqual(r.feed(stream[3:9]), [(p.STATS, b"{}")])
        self.assertEqual(r.feed(stream[9:]), [(p.PING, b"12345678")])

    def test_cursor_payload(self):
        self.assertEqual(p.cursor_payload(0.25, 0.5, True), struct.pack(">ffB", 0.25, 0.5, 1))


if __name__ == "__main__":
    unittest.main()
```

`pc/tests/test_annexb.py`：
```python
import unittest
from usbscreen.annexb import AccessUnitSplitter

SPS = b"\x00\x00\x00\x01\x67\x64"
PPS = b"\x00\x00\x00\x01\x68\xee"
IDR = b"\x00\x00\x00\x01\x65\x88\x80\x01"   # first_mb_in_slice=0（第 2 字节最高位为 1）
P1 = b"\x00\x00\x00\x01\x41\x9a\x01"         # 新一帧的 P 片（结尾非 0，否则会和下一个 3 字节起始码拼成 4 字节起始码）
P2 = b"\x00\x00\x01\x41\x9b\x00"             # 3 字节起始码


class SplitterTest(unittest.TestCase):
    def test_groups_parameter_sets_with_first_slice(self):
        s = AccessUnitSplitter()
        out = s.feed(SPS + PPS + IDR + P1 + P2) + s.flush()
        self.assertEqual(out, [SPS + PPS + IDR, P1, P2])

    def test_byte_by_byte_feeding_gives_same_result(self):
        s = AccessUnitSplitter()
        data = SPS + PPS + IDR + P1 + P2
        out = []
        for i in range(len(data)):
            out += s.feed(data[i:i + 1])
        out += s.flush()
        self.assertEqual(out, [SPS + PPS + IDR, P1, P2])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行，确认失败**

Run: `python -m unittest discover -s pc/tests -t pc -v`
Expected: `ModuleNotFoundError: No module named 'usbscreen.protocol'`

- [ ] **Step 3: 实现**

`pc/usbscreen/protocol.py`：
```python
"""消息格式：类型 u8 + 长度 u32 大端 + 内容。"""
import struct

CURSOR, PING, VIDEO, STATS = 1, 2, 4, 5
_HEADER = struct.Struct(">BI")


def encode(mtype, payload=b""):
    return _HEADER.pack(mtype, len(payload)) + payload


def cursor_payload(x, y, visible):
    return struct.pack(">ffB", x, y, 1 if visible else 0)


class MessageReader:
    """喂入任意切分的字节流，吐出完整消息 (类型, 内容)。"""

    def __init__(self):
        self._buf = bytearray()

    def feed(self, data):
        self._buf += data
        out = []
        while len(self._buf) >= _HEADER.size:
            mtype, length = _HEADER.unpack_from(self._buf)
            end = _HEADER.size + length
            if len(self._buf) < end:
                break
            out.append((mtype, bytes(self._buf[_HEADER.size:end])))
            del self._buf[:end]
        return out
```

`pc/usbscreen/annexb.py`：
```python
"""把 ffmpeg 输出的 Annex-B 字节流增量切成「一帧一块」。

帧边界：SPS(7)/AUD(9) 开头，或 first_mb_in_slice==0 的片(1/5)开头，且当前块里已经有片。
"""


def _find_start_codes(buf):
    """返回 [(起始码位置, 起始码长度)]。"""
    res, i, n = [], 0, len(buf)
    while i + 3 <= n:
        if buf[i] == 0 and buf[i + 1] == 0:
            if buf[i + 2] == 1:
                res.append((i, 3)); i += 3; continue
            if i + 4 <= n and buf[i + 2] == 0 and buf[i + 3] == 1:
                res.append((i, 4)); i += 4; continue
        i += 1
    return res


class AccessUnitSplitter:
    def __init__(self):
        self._buf = bytearray()  # 只保留最后一个还没收完的 NAL，所以每次从头扫也很便宜
        self._nals = []         # 已切出、尚未成帧的 NAL（含起始码）
        self._has_slice = False

    def _take_nal(self, nal):
        h = 4 if nal[2] == 0 else 3
        t = nal[h] & 0x1F
        first_slice = t in (1, 5) and len(nal) > h + 1 and nal[h + 1] & 0x80
        out = []
        if (t in (7, 9) or first_slice) and self._has_slice:
            out.append(b"".join(self._nals))
            self._nals, self._has_slice = [], False
        self._nals.append(bytes(nal))
        self._has_slice = self._has_slice or t in (1, 5)
        return out

    def feed(self, data):
        self._buf += data
        codes = _find_start_codes(self._buf)
        out = []
        # 最后一个起始码之后的 NAL 可能还没收完，留着
        cut = 0
        for (a, _), (b, _) in zip(codes, codes[1:]):
            out += self._take_nal(self._buf[a:b])
            cut = b
        if cut:
            del self._buf[:cut]
        return out

    def flush(self):
        out = []
        if self._buf:
            out += self._take_nal(self._buf)
            self._buf = bytearray()
        if self._nals:
            out.append(b"".join(self._nals))
            self._nals, self._has_slice = [], False
        return out
```

- [ ] **Step 4: 运行，确认通过**

Run: `python -m unittest discover -s pc/tests -t pc -v`
Expected: 5 个测试全部 `ok`。

- [ ] **Step 5: 用真实码流核对帧数**

Run: `python -c "import sys; sys.path.insert(0,'pc'); from usbscreen.annexb import AccessUnitSplitter as S; s=S(); d=open('probe.h264','rb').read(); n=sum(len(s.feed(d[i:i+65536])) for i in range(0,len(d),65536))+len(s.flush()); print(n)"`
Expected: 约 1800（Task 1 Step 5 录了 30 秒、60 帧）。

- [ ] **Step 6: 提交**

```bash
git add pc/usbscreen/__init__.py pc/tests/__init__.py pc/usbscreen/protocol.py pc/usbscreen/annexb.py pc/tests/test_protocol.py pc/tests/test_annexb.py
git commit -m "pc: protocol framing and incremental Annex-B splitter"
```

---

### Task 3: usbmux 连接

**Files:**
- Create: `pc/usbscreen/usbmux.py`
- Test: `pc/tests/test_protocol.py`（追加 usbmux 报文测试）

**Interfaces:**
- Produces:
  - `usbmux.list_devices() -> list[dict]`，每项 `{"id": int, "udid": str, "conn": "USB"|"Network"}`
  - `usbmux.connect(device_id: int, port: int) -> socket.socket`（已设 TCP_NODELAY，失败抛 `ConnectionError`，消息里带 usbmux 返回码）
  - `usbmux.pack_request(msg: dict, tag: int) -> bytes`

- [ ] **Step 1: 追加失败的测试**（加在 `test_protocol.py` 末尾的类里）

```python
import plistlib
from usbscreen import usbmux


class UsbmuxTest(unittest.TestCase):
    def test_pack_request_header(self):
        raw = usbmux.pack_request({"MessageType": "ListDevices"}, tag=7)
        length, version, mtype, tag = struct.unpack("<IIII", raw[:16])
        self.assertEqual((length, version, mtype, tag), (len(raw), 1, 8, 7))
        self.assertEqual(plistlib.loads(raw[16:])["MessageType"], "ListDevices")
```

- [ ] **Step 2: 运行，确认失败**

Run: `python -m unittest discover -s pc/tests -t pc -v`
Expected: `ImportError: cannot import name 'usbmux'`

- [ ] **Step 3: 实现**

```python
"""通过 Apple Mobile Device Service（usbmuxd 协议，127.0.0.1:27015）连到 iPad 上的端口。"""
import plistlib
import socket
import struct

ADDR = ("127.0.0.1", 27015)
_BASE = {"ClientVersionString": "usb-second-screen", "ProgName": "usb-second-screen"}


def pack_request(msg, tag):
    body = plistlib.dumps({**_BASE, **msg})
    return struct.pack("<IIII", 16 + len(body), 1, 8, tag) + body


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("usbmux 连接被关闭")
        buf += chunk
    return buf


def _request(sock, msg, tag):
    sock.sendall(pack_request(msg, tag))
    length = struct.unpack("<IIII", _recv_exact(sock, 16))[0]
    return plistlib.loads(_recv_exact(sock, length - 16))


def list_devices():
    with socket.create_connection(ADDR, timeout=3) as s:
        reply = _request(s, {"MessageType": "ListDevices"}, 1)
    return [{"id": d["DeviceID"], "udid": d["Properties"].get("SerialNumber", ""),
             "conn": d["Properties"].get("ConnectionType", "")} for d in reply.get("DeviceList", [])]


def connect(device_id, port):
    s = socket.create_connection(ADDR, timeout=3)
    reply = _request(s, {"MessageType": "Connect", "DeviceID": device_id, "PortNumber": socket.htons(port)}, 2)
    if reply.get("Number") != 0:
        s.close()
        raise ConnectionError(f"usbmux Connect 返回 {reply.get('Number')}（3 表示 iPad 上的 App 没在监听）")
    s.settimeout(None)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return s
```

- [ ] **Step 4: 运行单测通过；再对真机核对**

Run: `python -m unittest discover -s pc/tests -t pc -v`，然后 `python -c "import sys; sys.path.insert(0,'pc'); from usbscreen import usbmux; print(usbmux.list_devices())"`
Expected: 单测全 ok；真机输出含一项 `'conn': 'USB'`。

- [ ] **Step 5: 提交**

```bash
git add pc/usbscreen/usbmux.py pc/tests/test_protocol.py
git commit -m "pc: usbmux device listing and connect"
```

---

### Task 4: 画面源（ffmpeg 子进程 + 切帧）

**Files:**
- Create: `pc/usbscreen/video.py`
- Test: `pc/tests/test_video_cmd.py`

**Interfaces:**
- Consumes: `annexb.AccessUnitSplitter`；Task 1 notes 里的 `device_idx`/`output_idx` 与编码参数。
- Produces:
  - `video.ffmpeg_cmd(ffmpeg: str, device_idx: int, output_idx: int, fps: int = 60, bitrate_m: int = 15) -> list[str]`
  - `video.find_output(ffmpeg: str, width: int, height: int) -> tuple[int, int]`（找不到抛 `RuntimeError`）
  - `video.VideoSource(cmd: list[str])`：`frames()` 生成器逐帧产出 `bytes`；`close()`

- [ ] **Step 1: 写失败的测试**

```python
import unittest
from usbscreen import video


class FfmpegCmdTest(unittest.TestCase):
    def test_cmd_contains_capture_and_low_latency_encode(self):
        cmd = video.ffmpeg_cmd("ffmpeg.exe", 0, 1, fps=60, bitrate_m=15)
        joined = " ".join(cmd)
        self.assertIn("ddagrab=device_idx=0:output_idx=1:framerate=60:draw_mouse=0", joined)
        self.assertIn("-c:v h264_amf", joined)
        self.assertIn("-bf 0", joined)
        self.assertEqual(cmd[-2:], ["h264", "pipe:1"])

    def test_parse_resolution_from_ffmpeg_log(self):
        log = "Stream #0:0: Video: d3d11(progressive), d3d11, 1600x1200, 1 fps"
        self.assertEqual(video.parse_resolution(log), (1600, 1200))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 运行，确认失败**

Run: `python -m unittest discover -s pc/tests -t pc -v`
Expected: `ImportError: cannot import name 'video'`

- [ ] **Step 3: 实现**（编码参数以 Task 1 notes 的最终命令为准；下面是计划默认值）

```python
"""用 ffmpeg 截虚拟屏并硬件编码，按帧产出 H.264 Annex-B。"""
import re
import subprocess

from .annexb import AccessUnitSplitter

_NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW


def ffmpeg_cmd(ffmpeg, device_idx, output_idx, fps=60, bitrate_m=15):
    src = f"ddagrab=device_idx={device_idx}:output_idx={output_idx}:framerate={fps}:draw_mouse=0"
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
            "-f", "lavfi", "-i", src,
            "-c:v", "h264_amf", "-usage", "ultralowlatency", "-rc", "cbr",
            "-b:v", f"{bitrate_m}M", "-maxrate", f"{bitrate_m + 5}M", "-bf", "0", "-g", "600",
            "-bsf:v", "dump_extra", "-flush_packets", "1", "-f", "h264", "pipe:1"]


def parse_resolution(log):
    m = re.search(r"Video: d3d11.*?, (\d{3,5})x(\d{3,5})", log)
    return (int(m.group(1)), int(m.group(2))) if m else None


def find_output(ffmpeg, width, height):
    """逐个试 device_idx 0~1、output_idx 0~3，返回分辨率匹配的那个。"""
    for dev in range(2):
        for out in range(4):
            r = subprocess.run([ffmpeg, "-hide_banner", "-f", "lavfi", "-i",
                                f"ddagrab=device_idx={dev}:output_idx={out}:framerate=1",
                                "-frames:v", "1", "-f", "null", "-"],
                               capture_output=True, text=True, creationflags=_NO_WINDOW)
            if parse_resolution(r.stderr) == (width, height):
                return dev, out
    raise RuntimeError(f"找不到 {width}x{height} 的虚拟屏")


class VideoSource:
    def __init__(self, cmd):
        self._p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                   bufsize=0, creationflags=_NO_WINDOW)
        self._splitter = AccessUnitSplitter()

    def frames(self):
        while True:
            chunk = self._p.stdout.read(65536)
            if not chunk:
                return
            yield from self._splitter.feed(chunk)

    def close(self):
        if self._p.poll() is None:
            self._p.kill()
        self._p.wait()
```

- [ ] **Step 4: 单测通过 + 真机冒烟**

Run: `python -m unittest discover -s pc/tests -t pc -v`
然后：`python -c "import sys,time; sys.path.insert(0,'pc'); from usbscreen import video as v; d,o=v.find_output(r'bin\ffmpeg.exe',1600,1200); s=v.VideoSource(v.ffmpeg_cmd(r'bin\ffmpeg.exe',d,o)); t=time.time(); n=0
for f in s.frames():
    n+=1
    if n==300: break
print(d,o,n/(time.time()-t)); s.close()"`
Expected: 打印虚拟屏的 `device_idx output_idx` 和接近 60 的帧率（期间在虚拟屏上拖窗口）。

- [ ] **Step 5: 提交**

```bash
git add pc/usbscreen/video.py pc/tests/test_video_cmd.py
git commit -m "pc: ffmpeg ddagrab + h264_amf video source"
```

---

### Task 5: 光标钩子

**Files:**
- Create: `pc/usbscreen/cursor.py`

**Interfaces:**
- Consumes: 无
- Produces: `cursor.run_hook(rect: tuple[int, int, int, int], on_move: Callable[[float, float, bool], None], stop: threading.Event) -> None`（阻塞，在调用线程跑消息循环；`stop` 置位后 50ms 内返回）；`cursor.monitor_rect(width: int, height: int) -> tuple[int, int, int, int]`（按分辨率找虚拟屏的物理像素矩形）

- [ ] **Step 1: 实现**（Windows API 绑定，无可单测的纯逻辑；第 1 期已验证钩子 125Hz 送达）

```python
"""低级鼠标钩子：鼠标一动就回调 (x, y, 是否在虚拟屏内)，x/y 为相对虚拟屏的 0~1。"""
import ctypes
import ctypes.wintypes as wt
import threading

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, ctypes.c_void_p, ctypes.c_ulong]
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.WPARAM, wt.LPARAM]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
WM_MOUSEMOVE, WM_QUIT, WH_MOUSE_LL = 0x0200, 0x0012, 14


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", wt.POINT), ("mouseData", ctypes.c_ulong), ("flags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_size_t)]


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", ctypes.c_ulong)]


def _dpi_aware():
    ctypes.windll.shcore.SetProcessDpiAwareness(2)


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


def run_hook(rect, on_move, stop):
    _dpi_aware()
    left, top, right, bottom = rect
    w, h = right - left, bottom - top

    @HOOKPROC
    def proc(code, wparam, lparam):
        if code == 0 and wparam == WM_MOUSEMOVE:
            pt = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents.pt
            try:
                on_move((pt.x - left) / w, (pt.y - top) / h, left <= pt.x < right and top <= pt.y < bottom)
            except Exception:
                pass  # 发送失败由会话自己发现并结束，钩子不能抛异常
        return user32.CallNextHookEx(None, code, wparam, lparam)

    tid = kernel32.GetCurrentThreadId()
    hook = user32.SetWindowsHookExW(WH_MOUSE_LL, proc, kernel32.GetModuleHandleW(None), 0)
    if not hook:
        raise OSError("安装鼠标钩子失败")

    def waiter():
        stop.wait()
        user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)

    threading.Thread(target=waiter, daemon=True).start()
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        pass
    user32.UnhookWindowsHookEx(ctypes.c_void_p(hook))
```

- [ ] **Step 2: 真机冒烟**

Run: `python -c "import sys,threading; sys.path.insert(0,'pc'); from usbscreen import cursor as c; r=c.monitor_rect(1600,1200); print(r); e=threading.Event(); threading.Timer(5,e.set).start(); n=[0]; c.run_hook(r, lambda x,y,v: n.__setitem__(0,n[0]+1), e); print('events', n[0])"`
Expected: 打印虚拟屏矩形；5 秒内晃鼠标，`events` 为数百。

- [ ] **Step 3: 提交**

```bash
git add pc/usbscreen/cursor.py
git commit -m "pc: low-level mouse hook for cursor position"
```

---

### Task 6: 会话与入口

**Files:**
- Create: `pc/usbscreen/session.py`
- Create: `pc/usbscreen/__main__.py`

**Interfaces:**
- Consumes: `protocol.encode/MessageReader/cursor_payload`、`usbmux.list_devices/connect`、`video.find_output/ffmpeg_cmd/VideoSource`、`cursor.monitor_rect/run_hook`
- Produces: `session.run_once(sock, video_cmd: list[str], rect, log) -> None`（连接断开时返回）；命令行 `python -m usbscreen run [--ffmpeg PATH]`

- [ ] **Step 1: 实现 `session.py`**

```python
"""一次连接：发画面 + 光标，读回 iPad 统计；任一方向出错即结束。"""
import json
import threading

from . import cursor, protocol
from .video import VideoSource


class Session:
    def __init__(self, sock, log):
        self.sock, self.log = sock, log
        self.lock = threading.Lock()
        self.stop = threading.Event()

    def send(self, mtype, payload=b""):
        with self.lock:
            self.sock.sendall(protocol.encode(mtype, payload))

    def reader(self):
        r = protocol.MessageReader()
        try:
            while not self.stop.is_set():
                data = self.sock.recv(65536)
                if not data:
                    break
                for mtype, payload in r.feed(data):
                    if mtype == protocol.PING:
                        self.send(protocol.PING, payload)
                    elif mtype == protocol.STATS:
                        self.log(f"iPad {json.loads(payload)}")
        except OSError:
            pass
        self.stop.set()


def run_once(sock, video_cmd, rect, log):
    s = Session(sock, log)
    threading.Thread(target=s.reader, daemon=True).start()

    def on_move(x, y, visible):
        if not s.stop.is_set():
            s.send(protocol.CURSOR, protocol.cursor_payload(x, y, visible))

    threading.Thread(target=cursor.run_hook, args=(rect, on_move, s.stop), daemon=True).start()
    src = VideoSource(video_cmd)
    try:
        for frame in src.frames():
            if s.stop.is_set():
                break
            s.send(protocol.VIDEO, frame)
    except OSError as e:
        log(f"发送中断：{e}")
    finally:
        s.stop.set()
        src.close()
        sock.close()
```

- [ ] **Step 2: 实现 `__main__.py`**

```python
import argparse
import sys
import time

from . import cursor, session, usbmux, video

WIDTH, HEIGHT, PORT = 1600, 1200, 27100


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def main():
    ap = argparse.ArgumentParser(prog="usbscreen")
    ap.add_argument("command", choices=["run", "probe"])
    ap.add_argument("--ffmpeg", default=r"bin\ffmpeg.exe")
    a = ap.parse_args()
    dev, out = video.find_output(a.ffmpeg, WIDTH, HEIGHT)
    rect = cursor.monitor_rect(WIDTH, HEIGHT)
    log(f"虚拟屏 ddagrab device_idx={dev} output_idx={out}，桌面矩形 {rect}")
    if a.command == "probe":
        return
    cmd = video.ffmpeg_cmd(a.ffmpeg, dev, out)
    while True:
        usb = [d for d in usbmux.list_devices() if d["conn"] == "USB"]
        if not usb:
            time.sleep(2); continue
        try:
            sock = usbmux.connect(usb[0]["id"], PORT)
        except (ConnectionError, OSError) as e:
            log(f"连不上 iPad：{e}"); time.sleep(2); continue
        log("已连上 iPad，开始推流")
        session.run_once(sock, cmd, rect, log)
        log("连接结束，2 秒后重连")
        time.sleep(2)


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 3: 单测仍全过；probe 冒烟**

Run: `python -m unittest discover -s pc/tests -t pc -v`，然后 `cd pc && python -m usbscreen probe --ffmpeg ..\bin\ffmpeg.exe`
Expected: 单测全 ok；打印虚拟屏的 `device_idx/output_idx` 和桌面矩形。

- [ ] **Step 4: 提交**

```bash
git add pc/usbscreen/session.py pc/usbscreen/__main__.py
git commit -m "pc: session loop and run/probe entry point"
```

---

### Task 7: iPad App（全屏视频 + 异步解码 + 收到就画的光标）与云端编译

**Files:**
- Create: `ios/project.yml`
- Create: `ios/Sources/Server.swift`
- Create: `ios/Sources/VideoDecoder.swift`
- Create: `ios/Sources/App.swift`
- Create: `.github/workflows/build-ios.yml`

**Interfaces:**
- Consumes: 协议类型 1/2/4/5（见 Global Constraints）
- Produces: 未签名 `USBSecondScreen.ipa`（Bundle ID `io.github.usbsecondscreen.app`，显示名「USB副屏」）

- [ ] **Step 1: `ios/project.yml`**

```yaml
name: USBSecondScreen
options:
  bundleIdPrefix: io.github.usbsecondscreen
  deploymentTarget:
    iOS: "12.0"
targets:
  USBSecondScreen:
    type: application
    platform: iOS
    sources: [Sources]
    info:
      path: Sources/Info.plist
      properties:
        CFBundleDisplayName: USB副屏
        UIRequiresFullScreen: true
        UIStatusBarHidden: true
        UIViewControllerBasedStatusBarAppearance: false
        UISupportedInterfaceOrientations~ipad: [UIInterfaceOrientationLandscapeLeft, UIInterfaceOrientationLandscapeRight]
        UISupportedInterfaceOrientations: [UIInterfaceOrientationLandscapeLeft, UIInterfaceOrientationLandscapeRight]
    settings:
      base:
        TARGETED_DEVICE_FAMILY: "2"
        SWIFT_VERSION: "5.0"
        PRODUCT_BUNDLE_IDENTIFIER: io.github.usbsecondscreen.app
        CODE_SIGNING_ALLOWED: "NO"
        CODE_SIGNING_REQUIRED: "NO"
        ENABLE_BITCODE: "NO"
```

- [ ] **Step 2: `ios/Sources/Server.swift`**（第 1 期 Server 精简：去掉测速，光标只取 x/y/visible）

```swift
import Foundation

enum MsgType: UInt8 { case cursor = 1, ping = 2, video = 4, stats = 5 }

protocol ServerDelegate: AnyObject {
    func serverStateChanged(_ text: String)
    func serverCursor(x: Float, y: Float, visible: Bool)
    func serverVideo(_ data: Data)
}

final class Server {
    static let port: UInt16 = 27100
    weak var delegate: ServerDelegate?
    private var clientFD: Int32 = -1
    private let writeLock = NSLock()

    func start() { Thread.detachNewThread { [weak self] in self?.acceptLoop() } }

    func send(type: MsgType, payload: Data) {
        writeLock.lock(); defer { writeLock.unlock() }
        guard clientFD >= 0 else { return }
        var len = UInt32(payload.count).bigEndian
        var packet = Data([type.rawValue]); packet.append(Data(bytes: &len, count: 4)); packet.append(payload)
        packet.withUnsafeBytes { raw in
            var off = 0
            while off < packet.count {
                let n = Darwin.send(clientFD, raw.baseAddress! + off, packet.count - off, 0)
                if n <= 0 { return }
                off += n
            }
        }
    }

    private func acceptLoop() {
        let listenFD = socket(AF_INET, SOCK_STREAM, 0)
        var yes: Int32 = 1
        setsockopt(listenFD, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = Server.port.bigEndian
        addr.sin_addr.s_addr = INADDR_ANY
        let bound = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(listenFD, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
        guard bound == 0, listen(listenFD, 1) == 0 else {
            delegate?.serverStateChanged("监听端口 \(Server.port) 失败 errno=\(errno)"); return
        }
        delegate?.serverStateChanged("等待电脑连接")
        while true {
            let fd = accept(listenFD, nil, nil)
            if fd < 0 { continue }
            setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, socklen_t(MemoryLayout<Int32>.size))
            setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout<Int32>.size))
            writeLock.lock(); clientFD = fd; writeLock.unlock()
            delegate?.serverStateChanged("")
            readLoop(fd)
            writeLock.lock(); close(fd); clientFD = -1; writeLock.unlock()
            delegate?.serverStateChanged("连接断开，等待电脑重连")
        }
    }

    private func readExactly(_ fd: Int32, _ count: Int) -> Data? {
        var data = Data(count: count)
        var off = 0
        let ok = data.withUnsafeMutableBytes { (raw: UnsafeMutableRawBufferPointer) -> Bool in
            while off < count {
                let n = recv(fd, raw.baseAddress! + off, count - off, 0)
                if n <= 0 { return false }
                off += n
            }
            return true
        }
        return ok ? data : nil
    }

    private func readLoop(_ fd: Int32) {
        while true {
            guard let h = readExactly(fd, 5) else { return }
            let len = Int(UInt32(h[1]) << 24 | UInt32(h[2]) << 16 | UInt32(h[3]) << 8 | UInt32(h[4]))
            guard len <= 16 * 1024 * 1024, let p = len > 0 ? readExactly(fd, len) : Data() else { return }
            switch MsgType(rawValue: h[0]) {
            case .cursor? where p.count >= 9:
                func f(_ i: Int) -> Float { Float(bitPattern: p.dropFirst(i).prefix(4).reduce(0) { $0 << 8 | UInt32($1) }) }
                delegate?.serverCursor(x: f(0), y: f(4), visible: p[p.startIndex + 8] != 0)
            case .ping?: send(type: .ping, payload: p)
            case .video?: delegate?.serverVideo(p)
            default: break
            }
        }
    }
}
```

- [ ] **Step 3: `ios/Sources/VideoDecoder.swift`**（改为异步解码）

```swift
import Foundation
import VideoToolbox
import CoreMedia
import QuartzCore

/// Annex-B 帧 → 硬件异步解码 → 回调交出画面。统计在回调线程累加，读写用锁保护。
final class VideoDecoder {
    var onFrame: ((CVImageBuffer) -> Void)?
    private let statsLock = NSLock()
    private var frames = 0, errors = 0, msTotal = 0.0, msMax = 0.0
    private var sps: Data?, pps: Data?
    private var format: CMVideoFormatDescription?
    private var session: VTDecompressionSession?

    func takeStats() -> (fps: Int, errors: Int, avgMs: Double, maxMs: Double) {
        statsLock.lock(); defer { frames = 0; errors = 0; msTotal = 0; msMax = 0; statsLock.unlock() }
        return (frames, errors, frames > 0 ? msTotal / Double(frames) : 0, msMax)
    }

    private func record(ok: Bool, ms: Double) {
        statsLock.lock()
        if ok { frames += 1; msTotal += ms; msMax = max(msMax, ms) } else { errors += 1 }
        statsLock.unlock()
    }

    static func splitNALs(_ data: Data) -> [Data] {
        let b = [UInt8](data)
        var starts: [(Int, Int)] = []
        var i = 0
        while i + 2 < b.count {
            if b[i] == 0, b[i + 1] == 0 {
                if b[i + 2] == 1 { starts.append((i, i + 3)); i += 3; continue }
                if i + 3 < b.count, b[i + 2] == 0, b[i + 3] == 1 { starts.append((i, i + 4)); i += 4; continue }
            }
            i += 1
        }
        return starts.enumerated().compactMap { k, s in
            let end = k + 1 < starts.count ? starts[k + 1].0 : b.count
            return end > s.1 ? Data(b[s.1..<end]) : nil
        }
    }

    func decode(accessUnit: Data) {
        var slices: [Data] = []
        for nal in VideoDecoder.splitNALs(accessUnit) {
            switch nal[nal.startIndex] & 0x1F {
            case 7: if nal != sps { sps = nal; format = nil }
            case 8: if nal != pps { pps = nal; format = nil }
            case 1, 5: slices.append(nal)
            default: break
            }
        }
        if format == nil { rebuildSession() }
        guard let session = session, let format = format, !slices.isEmpty else { return }
        var avcc = Data()
        for s in slices { var l = UInt32(s.count).bigEndian; avcc.append(Data(bytes: &l, count: 4)); avcc.append(s) }
        var block: CMBlockBuffer?
        guard CMBlockBufferCreateWithMemoryBlock(allocator: kCFAllocatorDefault, memoryBlock: nil, blockLength: avcc.count,
                                                 blockAllocator: kCFAllocatorDefault, customBlockSource: nil, offsetToData: 0,
                                                 dataLength: avcc.count, flags: 0, blockBufferOut: &block) == noErr, let bb = block
        else { record(ok: false, ms: 0); return }
        _ = avcc.withUnsafeBytes { CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, blockBuffer: bb, offsetIntoDestination: 0, dataLength: avcc.count) }
        var sample: CMSampleBuffer?
        var size = avcc.count
        guard CMSampleBufferCreateReady(allocator: kCFAllocatorDefault, dataBuffer: bb, formatDescription: format, sampleCount: 1,
                                        sampleTimingEntryCount: 0, sampleTimingArray: nil, sampleSizeEntryCount: 1,
                                        sampleSizeArray: &size, sampleBufferOut: &sample) == noErr, let sb = sample
        else { record(ok: false, ms: 0); return }
        let t0 = CACurrentMediaTime()
        let st = VTDecompressionSessionDecodeFrame(session, sampleBuffer: sb, flags: [._EnableAsynchronousDecompression],
                                                   infoFlagsOut: nil) { [weak self] status, _, image, _, _ in
            guard let self = self else { return }
            if status == noErr, let image = image {
                self.record(ok: true, ms: (CACurrentMediaTime() - t0) * 1000)
                self.onFrame?(image)
            } else { self.record(ok: false, ms: 0) }
        }
        if st != noErr { record(ok: false, ms: 0) }
    }

    private func rebuildSession() {
        guard let sps = sps, let pps = pps else { return }
        if let s = session { VTDecompressionSessionWaitForAsynchronousFrames(s); VTDecompressionSessionInvalidate(s); session = nil }
        var fmt: CMFormatDescription?
        let st = sps.withUnsafeBytes { s in pps.withUnsafeBytes { p -> OSStatus in
            let ptrs = [s.bindMemory(to: UInt8.self).baseAddress!, p.bindMemory(to: UInt8.self).baseAddress!]
            return CMVideoFormatDescriptionCreateFromH264ParameterSets(allocator: kCFAllocatorDefault, parameterSetCount: 2,
                                                                       parameterSetPointers: ptrs, parameterSetSizes: [sps.count, pps.count],
                                                                       nalUnitHeaderLength: 4, formatDescriptionOut: &fmt)
        } }
        guard st == noErr, let f = fmt else { record(ok: false, ms: 0); return }
        format = f
        let attrs: [CFString: Any] = [kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange,
                                      kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any]]
        var s: VTDecompressionSession?
        VTDecompressionSessionCreate(allocator: kCFAllocatorDefault, formatDescription: f, decoderSpecification: nil,
                                     imageBufferAttributes: attrs as CFDictionary, outputCallback: nil, decompressionSessionOut: &s)
        session = s
        if let s = s { VTSessionSetProperty(s, key: kVTDecompressionPropertyKey_RealTime, value: kCFBooleanTrue) }
    }
}
```

- [ ] **Step 4: `ios/Sources/App.swift`**

```swift
import UIKit
import AVFoundation

@UIApplicationMain
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        application.isIdleTimerDisabled = true
        window = UIWindow(frame: UIScreen.main.bounds)
        window?.rootViewController = ViewController()
        window?.makeKeyAndVisible()
        return true
    }
}

final class ViewController: UIViewController, ServerDelegate {
    private let server = Server()
    private let decoder = VideoDecoder()
    private let videoLayer = AVSampleBufferDisplayLayer()
    private let dot = CALayer()
    private let status = UILabel()
    private var lastStats = CACurrentMediaTime()

    override var prefersStatusBarHidden: Bool { true }

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .black
        videoLayer.videoGravity = .resizeAspect
        view.layer.addSublayer(videoLayer)
        dot.bounds = CGRect(x: 0, y: 0, width: 14, height: 14)
        dot.cornerRadius = 7
        dot.backgroundColor = UIColor.white.cgColor
        dot.borderColor = UIColor.black.cgColor
        dot.borderWidth = 2
        dot.isHidden = true
        view.layer.addSublayer(dot)
        status.textColor = .white
        status.font = UIFont.systemFont(ofSize: 22, weight: .medium)
        status.textAlignment = .center
        status.text = "启动中"
        view.addSubview(status)
        decoder.onFrame = { [weak self] image in self?.enqueue(image) }
        server.delegate = self
        server.start()
        let link = CADisplayLink(target: self, selector: #selector(tick))
        link.add(to: .main, forMode: .common)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        videoLayer.frame = view.bounds
        status.frame = CGRect(x: 0, y: view.bounds.midY - 20, width: view.bounds.width, height: 40)
    }

    /// 每秒把解码统计发回电脑写日志
    @objc private func tick() {
        let now = CACurrentMediaTime()
        guard now - lastStats >= 1 else { return }
        lastStats = now
        let s = decoder.takeStats()
        let json = String(format: "{\"decode_fps\":%d,\"decode_errors\":%d,\"decode_ms_avg\":%.2f,\"decode_ms_max\":%.2f}", s.fps, s.errors, s.avgMs, s.maxMs)
        server.send(type: .stats, payload: Data(json.utf8))
    }

    private func enqueue(_ image: CVImageBuffer) {
        var fmt: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: image, formatDescriptionOut: &fmt)
        guard let f = fmt else { return }
        var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: .invalid, decodeTimeStamp: .invalid)
        var sample: CMSampleBuffer?
        CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: image, formatDescription: f,
                                                 sampleTiming: &timing, sampleBufferOut: &sample)
        guard let sb = sample else { return }
        if let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: true), CFArrayGetCount(arr) > 0 {
            let dict = unsafeBitCast(CFArrayGetValueAtIndex(arr, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(dict, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                                 Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
        }
        DispatchQueue.main.async {
            if self.videoLayer.status == .failed { self.videoLayer.flush() }
            self.videoLayer.enqueue(sb)
        }
    }

    // MARK: ServerDelegate（网络线程）
    func serverStateChanged(_ text: String) {
        DispatchQueue.main.async { self.status.text = text; self.status.isHidden = text.isEmpty }
    }

    /// 收到就画：坐标换算到视频实际显示区域（4:3 铺满时就是整个屏幕）
    func serverCursor(x: Float, y: Float, visible: Bool) {
        DispatchQueue.main.async {
            let r = AVMakeRect(aspectRatio: CGSize(width: 1600, height: 1200), insideRect: self.view.bounds)
            CATransaction.begin(); CATransaction.setDisableActions(true)
            self.dot.isHidden = !visible
            self.dot.position = CGPoint(x: r.minX + CGFloat(x) * r.width, y: r.minY + CGFloat(y) * r.height)
            CATransaction.commit()
        }
    }

    func serverVideo(_ data: Data) { decoder.decode(accessUnit: data) }
}
```

- [ ] **Step 5: `.github/workflows/build-ios.yml`**（固定镜像与 Xcode，避免 iOS 12 支持被升级掉）

```yaml
name: build-ios
on:
  push:
    paths: ["ios/**", ".github/workflows/build-ios.yml"]
  workflow_dispatch:
jobs:
  build:
    runs-on: macos-15
    steps:
      - uses: actions/checkout@v4
      - name: Select Xcode
        run: sudo xcode-select -s /Applications/Xcode_16.4.app && xcodebuild -version
      - name: Generate project
        run: brew install xcodegen && cd ios && xcodegen generate
      - name: Build (unsigned, arm64)
        run: |
          cd ios
          xcodebuild -project USBSecondScreen.xcodeproj -scheme USBSecondScreen -configuration Release \
            -sdk iphoneos -destination 'generic/platform=iOS' -derivedDataPath build \
            ARCHS=arm64 CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" build
      - name: Package IPA
        run: |
          cd ios && mkdir Payload
          cp -R build/Build/Products/Release-iphoneos/USBSecondScreen.app Payload/
          zip -qr USBSecondScreen.ipa Payload
          plutil -p Payload/USBSecondScreen.app/Info.plist | grep -E 'MinimumOSVersion|CFBundleIdentifier'
      - uses: actions/upload-artifact@v4
        with:
          name: USBSecondScreen-ipa
          path: ios/USBSecondScreen.ipa
```

注：`Xcode_16.4` 是计划时的选择；如果 macos-15 镜像上没有该目录，执行时先在工作流里 `ls /Applications | grep Xcode` 选一个仍支持 iOS 12 部署目标的版本，并把实际选择写进提交信息。

- [ ] **Step 6: 提交并推送，等待编译成功**

```bash
git add ios .github/workflows/build-ios.yml
git commit -m "ios: full-screen video with async HW decode and immediate cursor"
git push origin HEAD:main
```
Expected: GitHub Actions `build-ios` 成功，日志里 `MinimumOSVersion => 12.0`。

---

### Task 8: 端到端验收（第 1 步关口）

**Files:**
- Create: `docs/notes/step1-acceptance.md`

- [ ] **Step 1: 签名安装**

下载 artifact → `plumesign.exe sign -p USBSecondScreen.ipa --apple-id --register-and-install --udid <usbmux DeviceID>`（DeviceID 用 `usbmux.list_devices()` 查）。Expected: `Installation complete!`。新 Bundle ID 第一次装需在 iPad「设置 → 通用 → 设备管理」确认仍为已信任。

- [ ] **Step 2: 保持 Splashtop 运行，直接运行**（仅当 ddagrab 在 Splashtop 截屏时失败，才先停掉 Splashtop 再试）

Run: `cd pc && python -m usbscreen run --ffmpeg ..\bin\ffmpeg.exe > ..\run.log`，在 iPad 打开「USB副屏」。
Expected: iPad 显示虚拟屏桌面；窗口拖入可见；白色圆点光标跟随鼠标。

- [ ] **Step 3: 连续 10 分钟，统计帧率与错误**

Run: `python -c "import re,statistics; L=[l for l in open('run.log',encoding='utf-8',errors='replace') if 'decode_fps' in l]; f=[int(re.search(r\"'decode_fps': (\d+)\",l).group(1)) for l in L]; e=sum(int(re.search(r\"'decode_errors': (\d+)\",l).group(1)) for l in L); print(len(f),'秒 中位',statistics.median(f),'最低',min(f),'错误',e)"`
Expected: 有画面变化时帧率中位 ≥58、错误 0。（ddagrab 默认复制上一帧维持 60 fps，静止画面也应约 60 fps，见 docs/notes/ffmpeg-probe.md；帧率低就不正常。）

- [ ] **Step 4: 用户确认**

用户在 iPad 上看：字的清晰度可接受、鼠标手感不差于第 1 期「收到就画」。记录到 `docs/notes/step1-acceptance.md`（数据 + 用户原话 + 日期），提交并推送。

```bash
git add docs/notes/step1-acceptance.md
git commit -m "Step 1 acceptance results"
git push origin HEAD:main
```

---

## 后续（不在本计划内）

第 1 步验收通过后，分别写第 2 步（光标形状、握手、心跳、要完整帧、重连）、第 3 步（Wi-Fi 备用）、第 4 步（自启、续签、安装卸载、通知）的计划，参数以本步实测记录为准。
