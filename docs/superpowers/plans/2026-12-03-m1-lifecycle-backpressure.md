# 第 2 步里程碑 1「生命周期与背压」实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修掉「切回前台鼠标 2～3 秒不动」：光标和画面分两条连接，iPad 进后台先说一声，电脑按「没确认的帧数」判断积压并整条丢弃重来，断线后快速重连；同时把带内延迟和显示节奏的测量搭起来。

**Architecture:** 协议升到第 2 版。电脑和 iPad 之间两条 usbmux 连接，都连 27100，握手里声明用途：控制连接走握手、心跳请求与应答（顺带对时）、光标、统计、帧回报、暂停与恢复、要完整帧；画面连接只走画面配置和带序号、世代号的画面帧。每次编码器（重）启动是一个新「世代」：新开一条画面连接、世代号加一、第一帧是完整帧；重新对齐、暂停后恢复、iPad 要完整帧、降帧率都是「结束当前世代、开下一个」。电脑端仍是 Python 标准库加 ffmpeg 命令行，ffmpeg 输出仍是 Annex-B，由电脑拆成带长度的 NAL 再发。

**Tech Stack:** 电脑端 Python 3.14（只用标准库）+ `bin\ffmpeg.exe`（9.1 essentials，`ddagrab` + `h264_amf`）；iPad 端 Swift 5、iOS 12.0、VideoToolbox、AVFoundation；纯 Swift 逻辑用 Swift Package 在 GitHub Actions（macos-15、Xcode 16.4）上跑 `swift test`；XcodeGen 出工程；plumesign 签名安装。

**Spec:** `docs/superpowers/specs/2026-12-03-step2-match-duet-design.md`（第 5、8.1、9、10、11 节和第 12 节里程碑 1；测法在第 4 节）

**前置：** 里程碑 0 的计划（`docs/superpowers/plans/2026-12-03-m0-baseline.md`）已经做完。本计划用到它产出的 `pc/usbscreen/measure.py`、`measure_ui.py`、`cursor.primary_size()`、`run_hook(rect, on_move, stop, on_delay=None)`、子命令 `summarize` / `measure timer` / `measure chart`，以及基线报告。

## Global Constraints

- 电脑端只用 Python 标准库加 `ffmpeg.exe` 命令行，不引入第三方库（PyAV 等一律不用；这是使用者定的，里程碑 6 再议）。
- iPad 部署目标 iOS 12.0，不用任何 iOS 13 及以上才有的接口（不用 Swift 并发、Combine、SwiftUI、`UIScene`）。Swift 语言版本 5。
- 协议第 2 版的通用规则（规格 9.1）：每条消息 `类型 u8 + 长度 u32 大端 + 内容`；多字节整数一律大端；单条消息内容上限 4 MB，超过即断开该连接；不认识的消息类型跳过、不报错；时刻一律是「本端单调时钟的微秒数」`u64`；协议版本号 2。
- 端口：iPad 监听 27100，控制连接和画面连接都连它；usbmux 在 Windows 的 `127.0.0.1:27015`。
- 画面仍是 1600×1200、60 帧、CBR 15 Mbps、峰值 20 Mbps、无 B 帧。ffmpeg 滤镜链必须是 `ddagrab=output_idx=N:framerate=F:draw_mouse=0,hwdownload,format=bgra,format=nv12`（`ddagrab` 没有 `device_idx`；显卡帧直接给 `h264_amf` 会报错 18）。虚拟屏按分辨率找（现在是 `output_idx=1`、桌面坐标 x=1920）。
- 主程序由 Windows 的 Python 3.14 运行；测试要在 WSL 的 `python3` 和 Windows 上都通过：
  - WSL（仓库根目录）：`python3 -m unittest discover -s pc/tests -t pc -v`
  - Windows（从 WSL 调）：`WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc -v"`（在仓库根目录运行；`wslpath -w` 把当前目录换成反斜杠的 Windows 路径；`cmd.exe` 不能以 WSL 路径作当前目录启动，所以先 `cd /mnt/c`；`-s` 后面的路径也要用反斜杠）
- 只有 Windows 才有的模块（`cursor`、`tkinter` 窗口）必须在函数里延迟导入，WSL 上跑测试不能因为导入报 ERROR。
- 第 1 步的教训，写代码时必须守住：
  - 低级鼠标钩子的回调绝不阻塞、绝不发送：只存最新位置，由别的线程发（后到覆盖先到）。
  - 光标和画面不共用一条连接、不共用一把发送锁。
  - 对端关闭连接后，会话必须很快结束（测试里要求 2 秒内），并在日志里写明结束原因。
  - 有意重启编码器时，日志里不能出现「画面源自行结束」这种误报。
  - 切帧必须保持 C 速度（`bytes.find`），不写逐字节的 Python 循环。
- iPad App 只在 GitHub Actions 上编译（`macos-15`、Xcode 16.4）。macOS 机器可能排队或被取消，遇到就重跑（`gh run rerun <id>`），不要因此改代码。
- 使用者可能正开着 `python -m usbscreen run` 和 ffmpeg 在用副屏。**实施者不许启动、停止、重启它，不许运行会截屏或开窗口的命令**。签名安装、上机运行、ffmpeg 实机探测都标了【主控】或【主控 + 使用者】，不派给实施者。安装用 plumesign，`--udid` 填的是 usbmux 的 DeviceID 数字，不是 UDID。
- git 只在本工作树里用简单命令，不要 `cd` 到别的仓库目录。iOS 任务需要推送来触发编译时，用 `git push origin HEAD:main`（个人公开仓库，已授权）。
- 提交信息末尾空一行后写：`Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`（一字不差，不管实施者自己是什么模型）。
- 公开仓库：代码、文档、提交信息里不出现人名、公司名、内网地址、Apple ID、个人路径。日志、留存的码流、照片不进仓库。
- 代码注释和日志用中文，标识符用英文，沿用现有文件的风格。

## 协议第 2 版速查（本里程碑实现的部分）

握手（类型 8）是 UTF-8 JSON。电脑连上后立刻发；iPad 读到后回自己的（`role` 照抄电脑发来的）。电脑等 iPad 的握手最多 1 秒。

- 电脑 → iPad：`{"protocol": 2, "role": "control" 或 "video", "session": "16 位十六进制", "build": "…", "features": []}`
- iPad → 电脑：`{"protocol": 2, "role": …, "build": "…", "model": "iPad4,1", "os": "12.5.7", "screen": [2048, 1536], "refresh": 60, "wifi_ip": "", "features": [], "active_ms": 180}`（`active_ms` 是可选字段：App 回到前台已经多少毫秒）

| 类型 | 名称 | 连接 | 方向 | 内容（大端） |
|---|---|---|---|---|
| 1 | 光标位置 | 控制 | 电脑→iPad | `x f32, y f32, visible u8, t u64`（17 字节） |
| 2 | 心跳请求 | 控制 | 双向 | `seq u32, t u64` |
| 3 | 心跳应答 | 控制 | 双向 | `seq u32, t u64（原样带回）, t_rx u64` |
| 5 | 统计 | 控制 | iPad→电脑 | UTF-8 JSON，每秒一条 |
| 8 | 握手 | 两条都有 | 双向 | 见上 |
| 9 | 要完整帧 | 控制 | iPad→电脑 | `reason u8（1 解码出错、2 会话建不起来、3 长时间无帧）, code i32, epoch u16` |
| 10 | 暂停 | 控制 | iPad→电脑 | `reason u8（1 进后台、2 锁屏、3 其他）` |
| 11 | 恢复 | 控制 | iPad→电脑 | 空 |
| 12 | 帧回报 | 控制 | iPad→电脑 | `epoch u16, seq u32, t_recv u64, t_decoded u64, t_present u64`（没显示填 0） |
| 13 | 测量指令 | 控制 | 电脑→iPad | `mode u8（0 关、1 亮度探测）` + 可选矩形 4 个 `u16` |
| 14 | 测量结果 | 控制 | iPad→电脑 | 亮度探测：`mode u8=1, epoch u16, seq u32, luma u8, t_recv u64, t_decoded u64, t_present u64` |
| 15 | 再见 | 控制 | 双向 | `reason u8（1 版本不符、2 被新会话顶掉、3 会话号对不上、4 正常退出）` + UTF-8 说明 |
| 16 | 画面配置 | 画面 | 电脑→iPad | `epoch u16, width u16, height u16, fps u8, matrix u8, full_range u8, sps_len u16, sps, pps_len u16, pps` |
| 4 | 画面帧 | 画面 | 电脑→iPad | `epoch u16, seq u32, flags u8（位 0 完整帧）, t_out u64, damage_len u16, damage`，其后每个 NAL 前面 4 字节长度 |

规则：一个会话先有控制连接；画面连接的握手带同一个 `session`，对不上 iPad 就关掉。iPad 收到 `session` 不同的新控制连接，关掉旧会话的全部连接。每个世代先发一条画面配置再发帧，第一帧必须是完整帧；`seq` 在一个世代内从 0 递增；电脑端每个会话的世代从 1 开始数。

## 文件结构

```
shared/
  protocol-v2-vectors.json   新建  协议样例：每种消息的字节串和字段值，电脑端和 iPad 端的测试都读它
pc/usbscreen/
  protocol.py      重写  第 2 版常量、各消息的编码与解码、MessageReader（4 MB 上限）
  clock.py         新建  now_us()、ClockSync（心跳对时）
  backpressure.py  新建  纯逻辑：Backpressure、FpsPolicy、retry_delay、Throttle
  usbmux.py        修改  parse_event、listen()、DeviceWatcher（设备事件，断了退回轮询）
  annexb.py        修改  nal_units()
  video.py         修改  GOP（不发周期关键帧）、split_frame()、StreamTap（留存最近 2 秒码流）
  control.py       新建  handshake()、ControlChannel（心跳、对时、光标、消息分发）
  session.py       重写  Session（世代、画面发送、背压、暂停与恢复）、run_session()
  probe.py         新建  LatencyProbe（带内延迟探测的配对与分段）
  measure.py       修改  汇总里加心跳往返、未确认帧数、显示节奏、事件列表
  measure_ui.py    修改  run_flips（黑白翻转窗口）
  __main__.py      重写  supervise（设备事件 + 快速重连 + 旧版提示）、子命令 measure latency
pc/tests/
  test_protocol_v2.py  test_clock_backpressure.py  test_usbmux_listen.py  test_stream.py
  test_control.py  test_probe.py  test_main_supervise.py                      新建
  test_session.py                                                              重写
  test_protocol.py  test_video_cmd.py  test_measure.py                         修改
ios/
  project.yml                                修改  把 Core 的源码编进 App；Info.plist 带构建号
  Core/Package.swift                         新建  只为了在 macOS 上跑 swift test
  Core/Sources/USBScreenCore/Wire.swift      新建  协议解析与编码（纯 Foundation）
  Core/Sources/USBScreenCore/ClockSync.swift 新建  心跳对时
  Core/Sources/USBScreenCore/PacingStats.swift 新建 显示节奏统计
  Core/Tests/USBScreenCoreTests/CoreTests.swift 新建
  Sources/Server.swift        重写  Connection、每条连接一个读线程、握手、心跳、新会话顶掉旧会话
  Sources/VideoDecoder.swift  重写  画面配置建会话、世代、帧回报所需的时刻、主动丢弃会话、长时间无帧检查、亮度探测
  Sources/App.swift           重写  暂停与恢复、「恢复中」提示、显示节奏与光标延迟统计、帧回报
.github/workflows/build-ios.yml  修改  加 swift test；编译时带构建号
docs/notes/
  step2-m1-probe.md        新建  去掉周期关键帧的实机探测记录（主控）
  step2-m1-acceptance.md   新建  验收记录
.gitignore                 修改  decode-dumps/
```

日志行的约定：时间戳从本里程碑起带毫秒（`HH:MM:SS.mmm`）。`iPad {…}` 是 iPad 每秒统计；`PC {…}` 是电脑每秒统计（JSON，值是数值列表，键有 `bytes`、`send_ms`、`hook_ms`、`rtt_ms`、`unacked`、`out2present_ms`）。

---

### Task 1: 协议第 2 版的编码与解码，加两端共用的样例文件

**Files:**
- Create: `shared/protocol-v2-vectors.json`
- Modify: `pc/usbscreen/protocol.py`（整个文件替换）
- Create: `pc/tests/test_protocol_v2.py`

**Interfaces:**
- Consumes: 无。
- Produces（`from usbscreen import protocol as p`）:
  - 常量：`p.VERSION = 2`、`p.MAX_LEN = 4194304`；类型 `CURSOR=1 PING=2 PONG=3 VIDEO=4 STATS=5 HELLO=8 KEYFRAME=9 PAUSE=10 RESUME=11 ACK=12 MEASURE=13 MEASURE_RESULT=14 BYE=15 CONFIG=16`；`ROLE_CONTROL="control"`、`ROLE_VIDEO="video"`；`KF_DECODE_ERROR=1 KF_SESSION_REBUILT=2 KF_NO_FRAMES=3`；`PAUSE_BACKGROUND=1 PAUSE_LOCK=2 PAUSE_OTHER=3`；`BYE_VERSION=1 BYE_REPLACED=2 BYE_BAD_SESSION=3 BYE_QUIT=4`；`MEASURE_OFF=0 MEASURE_LUMA=1`；`FLAG_IDR=1`。
  - `p.ProtocolError(ConnectionError)`
  - `p.encode(mtype, payload=b"") -> bytes`（一条完整消息）
  - `p.pack(mtype, *fields) -> bytes`、`p.unpack(mtype, payload) -> tuple`，用于定长消息：`CURSOR (x, y, visible, t)`、`PING (seq, t)`、`PONG (seq, t, t_rx)`、`KEYFRAME (reason, code, epoch)`、`PAUSE (reason,)`、`ACK (epoch, seq, t_recv, t_decoded, t_present)`。
  - `p.pack_hello(dict) -> bytes`、`p.unpack_hello(payload) -> dict`
  - `p.pack_bye(reason, text="") -> bytes`、`p.unpack_bye(payload) -> (reason, text)`
  - `p.pack_measure(mode, rect=None) -> bytes`、`p.unpack_measure(payload) -> (mode, rect 或 None)`
  - `p.pack_luma(epoch, seq, luma, t_recv, t_decoded, t_present) -> bytes`、`p.unpack_luma(payload) -> 6 元组或 None`
  - `p.pack_config(epoch, width, height, fps, matrix, full_range, sps, pps) -> bytes`、`p.unpack_config(payload) -> 8 元组`
  - `p.pack_frame(epoch, seq, flags, t_out, nals: list[bytes], damage=b"") -> bytes`、`p.unpack_frame(payload) -> (epoch, seq, flags, t_out, damage, nals)`
  - `p.MessageReader().feed(data) -> list[(mtype, payload)]`，长度超过 `MAX_LEN` 抛 `ProtocolError`。
  - `p.cursor_payload(x, y, visible)`：第 1 版遗留，旧 `session.py` 还在用；任务 6 删除。
  - `shared/protocol-v2-vectors.json`：14 条样例，任务 9 的 Swift 测试也读它。

- [ ] **Step 1: 写样例文件**

`shared/protocol-v2-vectors.json`，内容一字不差（`hex` 是整条消息，含 5 字节头）：

```json
[
  {"name": "cursor", "type": 1, "hex": "01000000113e8000003f000000010001020304050607", "fields": {"x": 0.25, "y": 0.5, "visible": 1, "t": 283686952306183}},
  {"name": "ping", "type": 2, "hex": "020000000c000000070001020304050607", "fields": {"seq": 7, "t": 283686952306183}},
  {"name": "pong", "type": 3, "hex": "03000000140000000700010203040506070001020304050608", "fields": {"seq": 7, "t": 283686952306183, "t_rx": 283686952306184}},
  {"name": "keyframe", "type": 9, "hex": "090000000701ffffcd930003", "fields": {"reason": 1, "code": -12909, "epoch": 3}},
  {"name": "pause", "type": 10, "hex": "0a0000000101", "fields": {"reason": 1}},
  {"name": "resume", "type": 11, "hex": "0b00000000", "fields": {}},
  {"name": "ack", "type": 12, "hex": "0c0000001e00030000010200010203040506070001020304050609000102030405060a", "fields": {"epoch": 3, "seq": 258, "t_recv": 283686952306183, "t_decoded": 283686952306185, "t_present": 283686952306186}},
  {"name": "measure_luma_on", "type": 13, "hex": "0d0000000101", "fields": {"mode": 1}},
  {"name": "measure_rect", "type": 13, "hex": "0d0000000902000a0014012c0190", "fields": {"mode": 2, "rect": [10, 20, 300, 400]}},
  {"name": "luma", "type": 14, "hex": "0e0000002001000300000102c800010203040506070001020304050609000102030405060a", "fields": {"mode": 1, "epoch": 3, "seq": 258, "luma": 200, "t_recv": 283686952306183, "t_decoded": 283686952306185, "t_present": 283686952306186}},
  {"name": "bye", "type": 15, "hex": "0f0000001302e8a2abe696b0e4bc9ae8af9de9a1b6e68e89", "fields": {"reason": 2, "text": "被新会话顶掉"}},
  {"name": "config", "type": 16, "hex": "10000000150003064004b03c000000046764002a000468ee3c80", "fields": {"epoch": 3, "width": 1600, "height": 1200, "fps": 60, "matrix": 0, "full_range": 0, "sps": "6764002a", "pps": "68ee3c80"}},
  {"name": "frame", "type": 4, "hex": "04000000200003000001020100010203040506070000000000046588840a00000003419a02", "fields": {"epoch": 3, "seq": 258, "flags": 1, "t_out": 283686952306183, "damage": "", "nals": ["6588840a", "419a02"]}},
  {"name": "hello", "type": 8, "hex": "08000000587b2270726f746f636f6c223a322c22726f6c65223a22636f6e74726f6c222c2273657373696f6e223a2239663361356330323131616137376530222c226275696c64223a22646576222c226665617475726573223a5b5d7d", "fields": {"protocol": 2, "role": "control", "session": "9f3a5c0211aa77e0", "build": "dev", "features": []}}
]
```

- [ ] **Step 2: 写失败的测试**

`pc/tests/test_protocol_v2.py`：

```python
import json
import os
import random
import unittest

from usbscreen import protocol as p

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with open(os.path.join(ROOT, "shared", "protocol-v2-vectors.json"), encoding="utf-8") as f:
    VECTORS = {v["name"]: v for v in json.load(f)}

H = bytes.fromhex


def build(name, f):
    """按样例里的字段，用电脑端的编码函数拼出整条消息。"""
    if name == "cursor":
        return p.pack(p.CURSOR, f["x"], f["y"], f["visible"], f["t"])
    if name == "ping":
        return p.pack(p.PING, f["seq"], f["t"])
    if name == "pong":
        return p.pack(p.PONG, f["seq"], f["t"], f["t_rx"])
    if name == "keyframe":
        return p.pack(p.KEYFRAME, f["reason"], f["code"], f["epoch"])
    if name == "pause":
        return p.pack(p.PAUSE, f["reason"])
    if name == "resume":
        return p.encode(p.RESUME)
    if name == "ack":
        return p.pack(p.ACK, f["epoch"], f["seq"], f["t_recv"], f["t_decoded"], f["t_present"])
    if name in ("measure_luma_on", "measure_rect"):
        return p.pack_measure(f["mode"], f.get("rect"))
    if name == "luma":
        return p.pack_luma(f["epoch"], f["seq"], f["luma"], f["t_recv"], f["t_decoded"], f["t_present"])
    if name == "bye":
        return p.pack_bye(f["reason"], f["text"])
    if name == "config":
        return p.pack_config(f["epoch"], f["width"], f["height"], f["fps"], f["matrix"], f["full_range"],
                             H(f["sps"]), H(f["pps"]))
    if name == "frame":
        return p.pack_frame(f["epoch"], f["seq"], f["flags"], f["t_out"], [H(n) for n in f["nals"]], H(f["damage"]))
    if name == "hello":
        return p.pack_hello(f)
    raise KeyError(name)


class VectorTest(unittest.TestCase):
    def test_every_vector_encodes_to_the_shared_bytes(self):
        self.assertEqual(len(VECTORS), 14)
        for name, v in VECTORS.items():
            with self.subTest(name):
                msg = build(name, v["fields"])
                self.assertEqual(msg.hex(), v["hex"])
                self.assertEqual(msg[0], v["type"])

    def payload(self, name):
        return H(VECTORS[name]["hex"])[5:]

    def test_decoders_return_the_shared_fields(self):
        f = VECTORS["ack"]["fields"]
        self.assertEqual(p.unpack(p.ACK, self.payload("ack")),
                         (f["epoch"], f["seq"], f["t_recv"], f["t_decoded"], f["t_present"]))
        self.assertEqual(p.unpack(p.KEYFRAME, self.payload("keyframe")), (1, -12909, 3))
        self.assertEqual(p.unpack(p.CURSOR, self.payload("cursor")), (0.25, 0.5, 1, VECTORS["cursor"]["fields"]["t"]))
        self.assertEqual(p.unpack_hello(self.payload("hello")), VECTORS["hello"]["fields"])
        self.assertEqual(p.unpack_bye(self.payload("bye")), (2, "被新会话顶掉"))
        self.assertEqual(p.unpack_measure(self.payload("measure_luma_on")), (1, None))
        self.assertEqual(p.unpack_measure(self.payload("measure_rect")), (2, (10, 20, 300, 400)))
        f = VECTORS["luma"]["fields"]
        self.assertEqual(p.unpack_luma(self.payload("luma")),
                         (f["epoch"], f["seq"], f["luma"], f["t_recv"], f["t_decoded"], f["t_present"]))
        self.assertEqual(p.unpack_config(self.payload("config")),
                         (3, 1600, 1200, 60, 0, 0, H("6764002a"), H("68ee3c80")))
        f = VECTORS["frame"]["fields"]
        self.assertEqual(p.unpack_frame(self.payload("frame")),
                         (3, 258, 1, f["t_out"], b"", [H("6588840a"), H("419a02")]))

    def test_fixed_messages_ignore_trailing_optional_bytes(self):
        self.assertEqual(p.unpack(p.PAUSE, b"\x02extra"), (2,))


class MalformedTest(unittest.TestCase):
    def test_short_or_garbled_payloads_raise_protocol_error(self):
        cases = [lambda: p.unpack(p.ACK, b"\x00" * 5), lambda: p.unpack_hello(b"{oops"),
                 lambda: p.unpack_hello(b"[1]"), lambda: p.unpack_hello(b"\xff\xfe"), lambda: p.unpack_bye(b""),
                 lambda: p.unpack_measure(b""), lambda: p.unpack_luma(b"\x01\x00"),
                 lambda: p.unpack_config(b"\x00" * 9), lambda: p.unpack_config(b"\x00" * 9 + b"\x00\x05ab"),
                 lambda: p.unpack_frame(b"\x00" * 3), lambda: p.unpack_frame(b"\x00" * 17 + b"\x00\x00\x00\x09ab")]
        for i, c in enumerate(cases):
            with self.subTest(i), self.assertRaises(p.ProtocolError):
                c()

    def test_protocol_error_is_a_connection_error(self):
        self.assertTrue(issubclass(p.ProtocolError, ConnectionError))

    def test_luma_decoder_returns_none_for_other_modes(self):
        self.assertIsNone(p.unpack_luma(b"\x02abc"))


class ReaderTest(unittest.TestCase):
    def test_arbitrarily_split_stream_yields_same_messages(self):
        msgs = [H(v["hex"]) for v in VECTORS.values()] + [p.encode(200, b"unknown type"), p.encode(p.STATS, b"{}")]
        stream = b"".join(msgs)
        want = [(m[0], m[5:]) for m in msgs]
        rnd = random.Random(1)
        for _ in range(50):
            r, got, i = p.MessageReader(), [], 0
            while i < len(stream):
                n = rnd.randint(1, 40)
                got += r.feed(stream[i:i + n])
                i += n
            self.assertEqual(got, want)

    def test_length_cap(self):
        r = p.MessageReader()
        self.assertEqual(r.feed(b"\x04" + (p.MAX_LEN).to_bytes(4, "big")), [])  # 正好等于上限：允许，等内容
        with self.assertRaises(p.ProtocolError):
            p.MessageReader().feed(b"\x04" + (p.MAX_LEN + 1).to_bytes(4, "big"))

    def test_constants(self):
        self.assertEqual((p.VERSION, p.MAX_LEN), (2, 4 * 1024 * 1024))
        self.assertEqual((p.CURSOR, p.PING, p.PONG, p.VIDEO, p.STATS, p.HELLO, p.KEYFRAME, p.PAUSE, p.RESUME, p.ACK,
                          p.MEASURE, p.MEASURE_RESULT, p.BYE, p.CONFIG), (1, 2, 3, 4, 5, 8, 9, 10, 11, 12, 13, 14, 15, 16))


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 3: 跑测试，确认失败**

Run（WSL，仓库根目录）: `python3 -m unittest discover -s pc/tests -t pc -p "test_protocol_v2.py" -v 2>&1 | tail -8`
Expected: 多数测试 ERROR 或 FAIL（`AttributeError: module 'usbscreen.protocol' has no attribute 'pack'` 等）。

- [ ] **Step 4: 写实现**

`pc/usbscreen/protocol.py` 整个文件替换为：

```python
"""协议第 2 版。每条消息：类型 u8 + 长度 u32 大端 + 内容。

多字节整数一律大端；时刻是「本端单调时钟的微秒数」u64。不认识的消息类型由调用方跳过。
"""
import json
import struct

VERSION = 2
MAX_LEN = 4 * 1024 * 1024  # 单条消息内容的长度上限，超过即断开该连接

CURSOR, PING, PONG, VIDEO, STATS = 1, 2, 3, 4, 5
HELLO, KEYFRAME, PAUSE, RESUME, ACK = 8, 9, 10, 11, 12
MEASURE, MEASURE_RESULT, BYE, CONFIG = 13, 14, 15, 16

ROLE_CONTROL, ROLE_VIDEO = "control", "video"
KF_DECODE_ERROR, KF_SESSION_REBUILT, KF_NO_FRAMES = 1, 2, 3       # 「要完整帧」的原因
PAUSE_BACKGROUND, PAUSE_LOCK, PAUSE_OTHER = 1, 2, 3               # 「暂停」的原因
BYE_VERSION, BYE_REPLACED, BYE_BAD_SESSION, BYE_QUIT = 1, 2, 3, 4  # 「再见」的原因
MEASURE_OFF, MEASURE_LUMA = 0, 1
FLAG_IDR = 1  # 画面帧 flags 的位 0：完整帧

_HEADER = struct.Struct(">BI")
_FIXED = {
    CURSOR: struct.Struct(">ffBQ"),    # x, y, visible, t（钩子回调时刻）
    PING: struct.Struct(">IQ"),        # seq, t（发送时刻）
    PONG: struct.Struct(">IQQ"),       # seq, t（原样带回）, t_rx（应答方收到请求的时刻）
    KEYFRAME: struct.Struct(">BiH"),   # reason, code, epoch
    PAUSE: struct.Struct(">B"),        # reason
    ACK: struct.Struct(">HIQQQ"),      # epoch, seq, t_recv, t_decoded, t_present
}
_LUMA = struct.Struct(">BHIBQQQ")      # mode=1, epoch, seq, luma, t_recv, t_decoded, t_present
_CONFIG = struct.Struct(">HHHBBB")     # epoch, width, height, fps, matrix, full_range
_FRAME = struct.Struct(">HIBQH")       # epoch, seq, flags, t_out, damage_len
_RECT = struct.Struct(">HHHH")
_U16 = struct.Struct(">H")
_U32 = struct.Struct(">I")


class ProtocolError(ConnectionError):
    """对端发来的字节不符合协议。"""


def encode(mtype, payload=b""):
    return _HEADER.pack(mtype, len(payload)) + payload


def pack(mtype, *fields):
    """定长消息（CURSOR、PING、PONG、KEYFRAME、PAUSE、ACK）→ 完整的一条消息。"""
    return encode(mtype, _FIXED[mtype].pack(*fields))


def unpack(mtype, payload):
    """定长消息的内容 → 字段元组。内容比格式长时忽略多出的部分（以后加可选字段）。"""
    s = _FIXED[mtype]
    if len(payload) < s.size:
        raise ProtocolError(f"消息 {mtype} 太短：{len(payload)} < {s.size}")
    return s.unpack_from(payload)


def pack_hello(fields):
    return encode(HELLO, json.dumps(fields, separators=(",", ":")).encode())


def unpack_hello(payload):
    try:
        d = json.loads(payload.decode("utf-8"))
    except ValueError as e:
        raise ProtocolError(f"握手不是合法 JSON：{e}") from e
    if not isinstance(d, dict):
        raise ProtocolError("握手不是 JSON 对象")
    return d


def pack_bye(reason, text=""):
    return encode(BYE, bytes([reason]) + text.encode())


def unpack_bye(payload):
    if not payload:
        raise ProtocolError("再见消息为空")
    return payload[0], payload[1:].decode("utf-8", "replace")


def pack_measure(mode, rect=None):
    return encode(MEASURE, bytes([mode]) + (_RECT.pack(*rect) if rect else b""))


def unpack_measure(payload):
    if not payload:
        raise ProtocolError("测量指令为空")
    rect = _RECT.unpack_from(payload, 1) if len(payload) >= 1 + _RECT.size else None
    return payload[0], rect


def pack_luma(epoch, seq, luma, t_recv, t_decoded, t_present):
    return encode(MEASURE_RESULT, _LUMA.pack(MEASURE_LUMA, epoch, seq, luma, t_recv, t_decoded, t_present))


def unpack_luma(payload):
    """亮度探测结果 → (epoch, seq, luma, t_recv, t_decoded, t_present)；不是亮度探测返回 None。"""
    if not payload or payload[0] != MEASURE_LUMA:
        return None
    if len(payload) < _LUMA.size:
        raise ProtocolError("亮度探测结果太短")
    return _LUMA.unpack_from(payload)[1:]


def pack_config(epoch, width, height, fps, matrix, full_range, sps, pps):
    return encode(CONFIG, _CONFIG.pack(epoch, width, height, fps, matrix, full_range)
                  + _U16.pack(len(sps)) + sps + _U16.pack(len(pps)) + pps)


def unpack_config(payload):
    """→ (epoch, width, height, fps, matrix, full_range, sps, pps)"""
    try:
        head = _CONFIG.unpack_from(payload)
        o = _CONFIG.size
        (n,) = _U16.unpack_from(payload, o)
        sps = payload[o + 2:o + 2 + n]
        o += 2 + n
        (m,) = _U16.unpack_from(payload, o)
        pps = payload[o + 2:o + 2 + m]
    except struct.error as e:
        raise ProtocolError(f"画面配置太短：{e}") from e
    if len(sps) != n or len(pps) != m:
        raise ProtocolError("画面配置里的参数集被截断")
    return head + (sps, pps)


def pack_frame(epoch, seq, flags, t_out, nals, damage=b""):
    """nals 是不带起始码的 NAL 列表；发出去时每个前面加 4 字节长度。"""
    parts = [_FRAME.pack(epoch, seq, flags, t_out, len(damage)), damage]
    for nal in nals:
        parts.append(_U32.pack(len(nal)))
        parts.append(nal)
    return encode(VIDEO, b"".join(parts))


def unpack_frame(payload):
    """→ (epoch, seq, flags, t_out, damage, NAL 列表)"""
    try:
        epoch, seq, flags, t_out, dlen = _FRAME.unpack_from(payload)
    except struct.error as e:
        raise ProtocolError(f"画面帧太短：{e}") from e
    o = _FRAME.size + dlen
    damage, nals = payload[_FRAME.size:o], []
    while o < len(payload):
        if o + 4 > len(payload):
            raise ProtocolError("画面帧里的 NAL 长度被截断")
        (n,) = _U32.unpack_from(payload, o)
        if o + 4 + n > len(payload):
            raise ProtocolError("画面帧里的 NAL 被截断")
        nals.append(payload[o + 4:o + 4 + n])
        o += 4 + n
    return epoch, seq, flags, t_out, damage, nals


class MessageReader:
    """喂入任意切分的字节流，吐出完整消息 (类型, 内容)。长度超过 MAX_LEN 抛 ProtocolError。"""

    def __init__(self):
        self._buf = bytearray()

    def feed(self, data):
        self._buf += data
        buf, out, pos = self._buf, [], 0
        while len(buf) - pos >= _HEADER.size:
            mtype, length = _HEADER.unpack_from(buf, pos)
            if length > MAX_LEN:
                raise ProtocolError(f"消息 {mtype} 长度 {length} 超过上限 {MAX_LEN}")
            end = pos + _HEADER.size + length
            if len(buf) < end:
                break
            out.append((mtype, bytes(buf[pos + _HEADER.size:end])))
            pos = end
        if pos:
            del buf[:pos]  # 一次 feed 只挪一次内存
        return out


def cursor_payload(x, y, visible):
    """第 1 版的光标内容（没有时刻）。只有旧的 session.py 还在用；任务 6 换掉它时一并删除。"""
    return struct.pack(">ffB", x, y, 1 if visible else 0)
```

- [ ] **Step 5: 跑全部测试，确认通过**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -4`
Expected: `Ran 64 tests`，`OK (skipped=6)`（原有 55 个 + 新增 9 个；旧的 `test_protocol.py`、`test_session.py` 不改也要照样通过）。

Run（Windows）: `WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc" 2>&1 | tail -4`
Expected: `OK`。

- [ ] **Step 6: 提交**

```bash
git add shared/protocol-v2-vectors.json pc/usbscreen/protocol.py pc/tests/test_protocol_v2.py
git commit -m "Protocol v2: message codecs and shared test vectors" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 2: 纯逻辑——对时、背压、降帧率、重连间隔

**Files:**
- Create: `pc/usbscreen/clock.py`
- Create: `pc/usbscreen/backpressure.py`
- Create: `pc/tests/test_clock_backpressure.py`

**Interfaces:**
- Consumes: 无（不依赖任务 1）。
- Produces:
  - `clock.now_us() -> int`：本端单调时钟的微秒数。
  - `clock.ClockSync(keep=10)`：`.on_pong(t_send, t_rx_remote, t_now) -> 往返微秒或 None`；`.offset_us`（对方时钟 − 本端时钟，没有样本时 `None`）；`.to_local(t_remote) -> int 或 None`。
  - `backpressure.Backpressure()`：`.reset()`、`.on_sent(seq, now_us)`、`.on_ack(seq, now_us)`、`.on_overflow()`、`.check(now_us) -> 原因字符串或 None`；属性 `.sent`、`.acked`、`.unacked`、`.overflows`；类常量 `UNACKED_LIMIT=6`、`UNACKED_HOLD_US=200000`、`OVERFLOW_LIMIT=3`。
  - `backpressure.FpsPolicy()`：`.fps`（60 或 30）；`.on_stats(inflight_max, thermal, now_s) -> bool`、`.on_realign(now_s) -> bool`、`.on_second(backlog: bool, now_s) -> bool`，返回值表示帧率是否变了。
  - `backpressure.retry_delay(elapsed_s) -> 秒`；`backpressure.Throttle(interval_s).ok(now_s) -> bool`。

规则出处（规格 5.2、5.4、4.1 甲）：未确认帧数 > 6 且持续 200 ms、或「上一帧没发完下一帧又来了」累计 3 次，就重新对齐；60 秒内重新对齐 2 次且 iPad「在解码中的帧数」持续 ≥ 3（本计划定为最近 3 条统计都 ≥ 3），帧率降到 30，连续 5 分钟没有积压升回 60；iPad 发热状态达到 2（严重）也降到 30；重连间隔前 2 秒每 100 ms、之后 10 秒每 250 ms、再之后每 1 秒；对时取最近 10 次里往返最短的那次。

- [ ] **Step 1: 写失败的测试**

`pc/tests/test_clock_backpressure.py`：

```python
import unittest

from usbscreen import clock
from usbscreen.backpressure import Backpressure, FpsPolicy, Throttle, retry_delay


class ClockSyncTest(unittest.TestCase):
    def test_offset_from_four_timestamps(self):
        c = clock.ClockSync()
        self.assertIsNone(c.offset_us)
        self.assertIsNone(c.to_local(5))
        # 本端 1000 发，对方时钟 501500 收到，本端 2000 收到应答：往返 1000，中点 1500，偏移 500000
        self.assertEqual(c.on_pong(1000, 501_500, 2000), 1000)
        self.assertEqual(c.offset_us, 500_000)
        self.assertEqual(c.to_local(501_500), 1500)

    def test_shortest_round_trip_of_last_ten_wins(self):
        c = clock.ClockSync()
        c.on_pong(0, 100_050, 100)      # 往返 100，偏移 100000
        c.on_pong(1000, 109_000, 9000)  # 往返 8000，偏移 104000：样本差，不采用
        self.assertEqual(c.offset_us, 100_000)
        for i in range(10):             # 再来 10 个往返 300 的样本，把往返 100 的那个挤出窗口
            c.on_pong(10_000 * i, 10_000 * i + 200_150, 10_000 * i + 300)
        self.assertEqual(c.offset_us, 200_000)

    def test_negative_round_trip_is_ignored(self):
        c = clock.ClockSync()
        self.assertIsNone(c.on_pong(5000, 1, 4000))
        self.assertIsNone(c.offset_us)

    def test_now_us_is_monotonic_microseconds(self):
        a = clock.now_us()
        b = clock.now_us()
        self.assertIsInstance(a, int)
        self.assertGreaterEqual(b, a)


class BackpressureTest(unittest.TestCase):
    def test_no_realign_while_acks_keep_up(self):
        b = Backpressure()
        for seq in range(100):
            b.on_sent(seq, seq * 16_667)
            b.on_ack(seq, seq * 16_667 + 15_000)
            self.assertIsNone(b.check(seq * 16_667 + 15_000))
        self.assertEqual(b.unacked, 0)

    def test_unacked_over_6_for_200ms_triggers(self):
        b = Backpressure()
        for seq in range(7):
            b.on_sent(seq, 1000 * seq)
        self.assertEqual(b.unacked, 7)          # 第 7 帧发出时（时刻 6000）开始超限
        self.assertIsNone(b.check(6000 + 199_999))
        self.assertIn("未确认帧数 7", b.check(6000 + 200_000))

    def test_exactly_6_unacked_never_triggers(self):
        b = Backpressure()
        for seq in range(6):
            b.on_sent(seq, 0)
        self.assertEqual(b.unacked, 6)
        self.assertIsNone(b.check(10_000_000))

    def test_ack_that_brings_it_back_resets_the_timer(self):
        b = Backpressure()
        for seq in range(8):
            b.on_sent(seq, 0)
        b.on_ack(1, 150_000)                     # 未确认降到 6
        self.assertIsNone(b.check(400_000))
        b.on_sent(8, 400_000)                    # 又超限，重新计时
        self.assertIsNone(b.check(599_999))
        self.assertIsNotNone(b.check(600_000))

    def test_old_ack_does_not_move_backwards(self):
        b = Backpressure()
        b.on_sent(5, 0)
        b.on_ack(4, 0)
        b.on_ack(2, 0)
        self.assertEqual(b.acked, 4)

    def test_three_overflows_trigger_and_reset_clears(self):
        b = Backpressure()
        b.on_overflow()
        b.on_overflow()
        self.assertIsNone(b.check(0))
        b.on_overflow()
        self.assertIn("累计 3 次", b.check(0))
        b.reset()
        self.assertIsNone(b.check(0))
        self.assertEqual((b.sent, b.acked, b.overflows), (-1, -1, 0))


class FpsPolicyTest(unittest.TestCase):
    def busy(self, f, now=0.0):
        for _ in range(3):
            f.on_stats(3, 0, now)

    def test_two_realigns_in_60s_with_busy_decoder_drop_to_30(self):
        f = FpsPolicy()
        self.busy(f)
        self.assertFalse(f.on_realign(10.0))
        self.assertTrue(f.on_realign(69.0))
        self.assertEqual(f.fps, 30)

    def test_realigns_more_than_60s_apart_do_not_drop(self):
        f = FpsPolicy()
        self.busy(f)
        f.on_realign(10.0)
        self.assertFalse(f.on_realign(71.0))
        self.assertEqual(f.fps, 60)

    def test_idle_decoder_does_not_drop(self):
        f = FpsPolicy()
        for v in (3, 3, 2):
            f.on_stats(v, 0, 0.0)
        f.on_realign(1.0)
        self.assertFalse(f.on_realign(2.0))
        self.assertEqual(f.fps, 60)

    def test_back_to_60_after_five_calm_minutes_with_hysteresis(self):
        f = FpsPolicy()
        self.busy(f)
        f.on_realign(0.0)
        f.on_realign(1.0)
        self.assertFalse(f.on_second(False, 300.0))
        self.assertFalse(f.on_second(True, 300.5))   # 有积压：重新计 5 分钟
        self.assertFalse(f.on_second(False, 600.0))
        self.assertTrue(f.on_second(False, 600.5))
        self.assertEqual(f.fps, 60)
        self.assertFalse(f.on_second(False, 9999.0))  # 已是 60，不再报变化

    def test_serious_thermal_drops_and_blocks_the_way_back(self):
        f = FpsPolicy()
        self.assertFalse(f.on_stats(0, 1, 0.0))
        self.assertTrue(f.on_stats(0, 2, 1.0))
        self.assertEqual(f.fps, 30)
        self.assertFalse(f.on_second(False, 1000.0))  # 还在发热
        f.on_stats(0, 0, 1000.0)
        self.assertFalse(f.on_second(False, 1299.0))
        self.assertTrue(f.on_second(False, 1300.0))


class ReconnectTest(unittest.TestCase):
    def test_retry_delay_schedule(self):
        self.assertEqual([retry_delay(t) for t in (0, 1.99, 2, 11.99, 12, 500)], [0.1, 0.1, 0.25, 0.25, 1.0, 1.0])

    def test_throttle_once_per_interval(self):
        t = Throttle(60)
        self.assertEqual([t.ok(x) for x in (0, 1, 59.9, 60, 61, 120)], [True, False, False, True, False, True])


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试，确认失败**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc -p "test_clock_backpressure.py" -v 2>&1 | tail -5`
Expected: ERROR，`ImportError: cannot import name 'clock'`。

- [ ] **Step 3: 写实现**

`pc/usbscreen/clock.py`：

```python
"""本端单调时钟（微秒）和靠心跳估算两端时钟偏移。"""
import collections
import time


def now_us():
    return time.perf_counter_ns() // 1000


class ClockSync:
    """offset_us = 对方时钟 − 本端时钟。每次心跳应答给一个样本，取最近 keep 次里往返最短的那次。"""

    def __init__(self, keep=10):
        self._samples = collections.deque(maxlen=keep)  # (往返微秒, 偏移微秒)

    def on_pong(self, t_send, t_rx_remote, t_now):
        """t_send：本端发请求的时刻；t_rx_remote：对方收到请求的时刻（对方时钟）；t_now：本端收到应答的时刻。

        返回这次往返的微秒数；时刻对不上（往返为负）返回 None，不计入样本。
        """
        rtt = t_now - t_send
        if rtt < 0:
            return None
        self._samples.append((rtt, t_rx_remote - (t_send + rtt // 2)))
        return rtt

    @property
    def offset_us(self):
        return min(self._samples)[1] if self._samples else None

    def to_local(self, t_remote):
        """对方时钟的时刻 → 本端时钟的时刻；还没有样本时返回 None。"""
        off = self.offset_us
        return None if off is None else t_remote - off
```

`pc/usbscreen/backpressure.py`：

```python
"""背压的纯逻辑：未确认帧数、重新对齐的触发条件、降帧率与升回的滞回、重连间隔、限频。不碰网络和时钟。"""
import collections


class Backpressure:
    """一个世代内的积压判断。时刻单位是微秒，由调用方传入。"""

    UNACKED_LIMIT = 6          # 未确认帧数超过它（约 100 ms）……
    UNACKED_HOLD_US = 200_000  # ……并持续这么久，就重新对齐
    OVERFLOW_LIMIT = 3         # 「上一帧还没发完下一帧又来了」累计这么多次，就重新对齐

    def __init__(self):
        self.reset()

    def reset(self):
        """新世代开始时调用。"""
        self.sent = self.acked = -1
        self.overflows = 0
        self._over_since = None

    @property
    def unacked(self):
        return self.sent - self.acked

    def _update(self, now):
        if self.unacked > self.UNACKED_LIMIT:
            if self._over_since is None:
                self._over_since = now
        else:
            self._over_since = None

    def on_sent(self, seq, now):
        self.sent = seq
        self._update(now)

    def on_ack(self, seq, now):
        if seq > self.acked:
            self.acked = seq
        self._update(now)

    def on_overflow(self):
        self.overflows += 1

    def check(self, now):
        """该重新对齐时返回原因（字符串），否则返回 None。"""
        if self.overflows >= self.OVERFLOW_LIMIT:
            return f"发送跟不上：上一帧没发完下一帧又来了，累计 {self.overflows} 次"
        if self._over_since is not None and now - self._over_since >= self.UNACKED_HOLD_US:
            return f"未确认帧数 {self.unacked} 超过 {self.UNACKED_LIMIT} 已持续 {(now - self._over_since) // 1000} ms"
        return None


class FpsPolicy:
    """iPad 持续跟不上时把帧率降到 30，平稳 5 分钟后升回 60。时刻单位是秒。不设中间档。"""

    WINDOW_S = 60.0       # 这么长时间内……
    REALIGNS = 2          # ……重新对齐达到这么多次，且 iPad「在解码中的帧数」持续 ≥ INFLIGHT，就降
    INFLIGHT = 3
    CALM_S = 300.0        # 连续这么久没有积压，升回 60
    THERMAL_SERIOUS = 2   # iPad 发热状态达到「严重」（ProcessInfo.thermalState 的 serious）也降

    def __init__(self):
        self.fps = 60
        self._realigns = collections.deque()
        self._inflight = collections.deque(maxlen=3)  # 最近 3 条统计里的 inflight_max
        self._thermal = 0
        self._calm_since = None

    def on_stats(self, inflight_max, thermal, now):
        """每收到一条 iPad 统计调用一次。帧率变了返回 True。"""
        self._inflight.append(inflight_max)
        self._thermal = thermal
        if thermal >= self.THERMAL_SERIOUS and self.fps == 60:
            return self._down(now)
        return False

    def on_realign(self, now):
        """每次因积压重新对齐后调用。帧率变了返回 True。"""
        self._realigns.append(now)
        while now - self._realigns[0] > self.WINDOW_S:
            self._realigns.popleft()
        self._calm_since = now
        busy = len(self._inflight) == self._inflight.maxlen and min(self._inflight) >= self.INFLIGHT
        if self.fps == 60 and len(self._realigns) >= self.REALIGNS and busy:
            return self._down(now)
        return False

    def on_second(self, backlog, now):
        """每秒调用一次；backlog 表示这一秒里未确认帧数超过了上限。帧率变了返回 True。"""
        if self.fps == 60:
            return False
        if backlog or self._thermal >= self.THERMAL_SERIOUS:
            self._calm_since = now
        elif now - self._calm_since >= self.CALM_S:
            self.fps = 60
            self._realigns.clear()
            return True
        return False

    def _down(self, now):
        self.fps = 30
        self._calm_since = now
        return True


def retry_delay(elapsed_s):
    """断开后已经过了 elapsed_s 秒，下一次重连前等多久：前 2 秒每 100 ms，之后 10 秒每 250 ms，再之后每 1 秒。"""
    if elapsed_s < 2:
        return 0.1
    if elapsed_s < 12:
        return 0.25
    return 1.0


class Throttle:
    """同一条提示至少隔 interval_s 秒才再记一次。"""

    def __init__(self, interval_s):
        self._interval = interval_s
        self._last = None

    def ok(self, now):
        if self._last is not None and now - self._last < self._interval:
            return False
        self._last = now
        return True
```

- [ ] **Step 4: 跑测试，确认通过**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc -p "test_clock_backpressure.py" -v 2>&1 | tail -4`
Expected: `Ran 17 tests`，`OK`。

Run（Windows，全量）: `WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc" 2>&1 | tail -4`
Expected: `OK`。

- [ ] **Step 5: 提交**

```bash
git add pc/usbscreen/clock.py pc/usbscreen/backpressure.py pc/tests/test_clock_backpressure.py
git commit -m "Pure logic for clock sync, backpressure, fps fallback and reconnect pacing" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 3: usbmux 设备事件（订阅接入和拔出，断了退回轮询）

**Files:**
- Modify: `pc/usbscreen/usbmux.py`
- Create: `pc/tests/test_usbmux_listen.py`

**Interfaces:**
- Consumes: 现有的 `usbmux.ADDR`、`pack_request(msg, tag)`、`_recv_exact(sock, n)`、`list_devices() -> [{"id", "udid", "conn"}]`、`connect(device_id, port) -> socket`（都不改签名）。
- Produces:
  - `usbmux._read_plist(sock) -> dict`：读一条「16 字节头 + plist」；`_request` 改成调用它。
  - `usbmux.parse_event(msg: dict) -> ("attached", 设备号, 连接方式) | ("detached", 设备号, "") | None`
  - `usbmux.listen()`：生成器，逐条产出 `parse_event` 的结果；连接断开或订阅被拒抛 `ConnectionError` / `OSError`。
  - `usbmux.DeviceWatcher()`：`.start()`、`.stop()`、`.device() -> 当前第一个 USB 设备号或 None`、`.changed`（`threading.Event`，设备列表每变一次置位，使用方自己 `clear`）；类常量 `POLL = 0.5`。

usbmux 的事件格式：订阅请求是 `{"MessageType": "Listen"}`；服务先回 `{"MessageType": "Result", "Number": 0}`，然后把已经接着的设备各推一条 `{"MessageType": "Attached", "DeviceID": n, "Properties": {"ConnectionType": "USB" 或 "Network", …}}`，之后设备拔出推 `{"MessageType": "Detached", "DeviceID": n}`。每条都是「16 字节小端头（总长、版本 1、类型 8、标签）+ plist」。

- [ ] **Step 1: 写失败的测试**

`pc/tests/test_usbmux_listen.py`：

```python
import plistlib
import socket
import struct
import threading
import time
import unittest
from unittest import mock

from usbscreen import usbmux


def frame(msg):
    body = plistlib.dumps(msg)
    return struct.pack("<IIII", 16 + len(body), 1, 8, 0) + body


ATTACH_USB = {"MessageType": "Attached", "DeviceID": 4, "Properties": {"ConnectionType": "USB", "SerialNumber": "X"}}
ATTACH_NET = {"MessageType": "Attached", "DeviceID": 5, "Properties": {"ConnectionType": "Network"}}
DETACH = {"MessageType": "Detached", "DeviceID": 4}


class FakeMux:
    """假的 usbmux 服务：每个连接读一条请求，Listen 走 on_listen(conn)，ListDevices 回 self.devices。"""

    def __init__(self, on_listen):
        self.on_listen, self.devices, self.listens = on_listen, [], 0
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.addr = self.srv.getsockname()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        with conn:
            try:
                req = usbmux._read_plist(conn)
                if req["MessageType"] == "Listen":
                    self.listens += 1
                    self.on_listen(conn)
                else:
                    conn.sendall(frame({"DeviceList": self.devices}))
            except (ConnectionError, OSError):
                pass

    def close(self):
        self.srv.close()


class ParseEventTest(unittest.TestCase):
    def test_attached_detached_and_noise(self):
        self.assertEqual(usbmux.parse_event(ATTACH_USB), ("attached", 4, "USB"))
        self.assertEqual(usbmux.parse_event(ATTACH_NET), ("attached", 5, "Network"))
        self.assertEqual(usbmux.parse_event(DETACH), ("detached", 4, ""))
        self.assertIsNone(usbmux.parse_event({"MessageType": "Result", "Number": 0}))
        self.assertIsNone(usbmux.parse_event({"MessageType": "Attached"}))
        self.assertEqual(usbmux.parse_event({"MessageType": "Attached", "DeviceID": 9}), ("attached", 9, ""))


class ListenTest(unittest.TestCase):
    def test_yields_events_then_raises_when_service_closes(self):
        def on_listen(conn):
            conn.sendall(frame({"MessageType": "Result", "Number": 0}) + frame(ATTACH_USB) + frame(DETACH))

        mux = FakeMux(on_listen)
        self.addCleanup(mux.close)
        got = []
        with mock.patch.object(usbmux, "ADDR", mux.addr), self.assertRaises(ConnectionError):
            for ev in usbmux.listen():
                got.append(ev)
        self.assertEqual(got, [("attached", 4, "USB"), ("detached", 4, "")])

    def test_refused_listen_raises(self):
        mux = FakeMux(lambda conn: conn.sendall(frame({"MessageType": "Result", "Number": 1})))
        self.addCleanup(mux.close)
        with mock.patch.object(usbmux, "ADDR", mux.addr), self.assertRaises(ConnectionError):
            next(usbmux.listen())


class DeviceWatcherTest(unittest.TestCase):
    def wait_for(self, cond, timeout=3):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.01)
        return False

    def test_tracks_usb_devices_from_events_only(self):
        go = threading.Event()

        def on_listen(conn):
            conn.sendall(frame({"MessageType": "Result", "Number": 0}) + frame(ATTACH_NET) + frame(ATTACH_USB))
            go.wait(5)
            conn.sendall(frame(DETACH))
            time.sleep(5)

        mux = FakeMux(on_listen)
        self.addCleanup(mux.close)
        with mock.patch.object(usbmux, "ADDR", mux.addr):
            w = usbmux.DeviceWatcher()
            self.addCleanup(w.stop)
            self.assertIsNone(w.device())
            w.start()
            self.assertTrue(self.wait_for(lambda: w.device() == 4))   # 无线的 5 不算
            self.assertTrue(w.changed.is_set())
            w.changed.clear()
            go.set()
            self.assertTrue(w.changed.wait(3))
            self.assertIsNone(w.device())

    def test_falls_back_to_polling_when_listen_is_refused(self):
        mux = FakeMux(lambda conn: conn.sendall(frame({"MessageType": "Result", "Number": 1})))
        self.addCleanup(mux.close)
        mux.devices = [{"DeviceID": 7, "Properties": {"ConnectionType": "USB", "SerialNumber": "Y"}}]
        with mock.patch.object(usbmux, "ADDR", mux.addr), mock.patch.object(usbmux.DeviceWatcher, "POLL", 0.05):
            w = usbmux.DeviceWatcher()
            self.addCleanup(w.stop)
            w.start()
            self.assertTrue(self.wait_for(lambda: w.device() == 7))
            mux.devices = []
            self.assertTrue(self.wait_for(lambda: w.device() is None))
            self.assertTrue(self.wait_for(lambda: mux.listens >= 3))   # 轮询期间一直在重试订阅


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试，确认失败**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc -p "test_usbmux_listen.py" -v 2>&1 | tail -8`
Expected: ERROR / FAIL，`AttributeError: module 'usbscreen.usbmux' has no attribute 'parse_event'`（以及 `_read_plist`、`listen`、`DeviceWatcher`）。

- [ ] **Step 3: 写实现**

`pc/usbscreen/usbmux.py`，三处改动：

（a）文件开头的导入加一行 `import threading`（放在 `import struct` 后面）。

（b）把现有的 `_request` 函数整个换成下面两个函数（把「读一条回复」拆出来，订阅也要用）：

```python
def _read_plist(sock):
    length = struct.unpack("<IIII", _recv_exact(sock, 16))[0]
    if length < 16:
        raise ConnectionError(f"usbmux 回复长度非法：{length}")
    try:
        reply = plistlib.loads(_recv_exact(sock, length - 16))
    except ValueError as e:
        raise ConnectionError(f"usbmux 回复不是合法 plist：{e}") from e
    if not isinstance(reply, dict):
        raise ConnectionError("usbmux 回复不是字典")
    return reply


def _request(sock, msg, tag):
    sock.sendall(pack_request(msg, tag))
    return _read_plist(sock)
```

（c）文件末尾追加：

```python
def parse_event(msg):
    """Listen 之后服务推来的一条消息 → ("attached", 设备号, 连接方式) / ("detached", 设备号, "")；别的消息返回 None。"""
    kind, dev = msg.get("MessageType"), msg.get("DeviceID")
    if not isinstance(dev, int):
        return None
    if kind == "Attached":
        props = msg.get("Properties")
        return "attached", dev, props.get("ConnectionType", "") if isinstance(props, dict) else ""
    if kind == "Detached":
        return "detached", dev, ""
    return None


def listen():
    """订阅设备接入和拔出：生成器，逐条产出 parse_event 的结果。

    订阅成功后服务会先把已经接着的设备各推一条 Attached。连接断开或服务拒绝时抛 ConnectionError / OSError。
    """
    s = socket.create_connection(ADDR, timeout=3)
    try:
        reply = _request(s, {"MessageType": "Listen"}, 3)
        if reply.get("Number") != 0:
            raise ConnectionError(f"usbmux Listen 返回 {reply.get('Number')}")
        s.settimeout(None)
        while True:
            ev = parse_event(_read_plist(s))
            if ev is not None:
                yield ev
    finally:
        s.close()


class DeviceWatcher:
    """后台线程跟踪现在接着哪些 USB 设备。

    平时靠 Listen 订阅；订阅断了就查一次设备列表、等 POLL 秒再重新订阅，等于退回轮询。
    """

    POLL = 0.5

    def __init__(self):
        self._ids = []
        self.changed = threading.Event()  # 设备列表每变一次置位一次；使用方 wait 之后自己 clear
        self._stop = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self._stop.set()

    def device(self):
        """当前接着的第一个 USB 设备号；没有返回 None。"""
        ids = self._ids
        return ids[0] if ids else None

    def _set(self, ids):
        if ids != self._ids:
            self._ids = ids
            self.changed.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                for kind, dev, conn in listen():
                    ids = list(self._ids)
                    if kind == "attached" and conn == "USB" and dev not in ids:
                        ids.append(dev)
                    elif kind == "detached" and dev in ids:
                        ids.remove(dev)
                    self._set(ids)
                    if self._stop.is_set():
                        return
            except (ConnectionError, OSError):
                pass
            try:
                self._set([d["id"] for d in list_devices() if d["conn"] == "USB"])
            except (ConnectionError, OSError):
                self._set([])
            self._stop.wait(self.POLL)
```

- [ ] **Step 4: 跑全部测试，确认通过**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -4`
Expected: `OK (skipped=6)`；`test_usbmux_listen.py` 的 5 个测试和 `test_protocol.py` 里原有的 usbmux 测试都通过。

Run（Windows）: `WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc" 2>&1 | tail -4`
Expected: `OK`。

- [ ] **Step 5: 提交**

```bash
git add pc/usbscreen/usbmux.py pc/tests/test_usbmux_listen.py
git commit -m "usbmux: subscribe to device events, fall back to polling" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 4: 码流整理——拆 NAL、去掉周期关键帧、留存最近 2 秒码流

**Files:**
- Create: `docs/notes/step2-m1-probe.md`（【主控】第 1 步写）
- Modify: `pc/usbscreen/annexb.py`
- Modify: `pc/usbscreen/video.py`
- Create: `pc/tests/test_stream.py`
- Modify: `pc/tests/test_video_cmd.py`
- Modify: `.gitignore`

**Interfaces:**
- Consumes: 现有的 `annexb._find_start_codes(buf, start=0) -> [(位置, 起始码长度)]`、`video.ffmpeg_cmd(ffmpeg, output_idx, fps=60, bitrate_m=15)`、`video.VideoSource`。
- Produces:
  - `annexb.nal_units(au: bytes) -> list[bytes]`：一帧拆成不带起始码的 NAL。
  - `video.GOP: int`（默认 `1000000`；以主控写进 `docs/notes/step2-m1-probe.md` 的结论为准）；`video.ffmpeg_cmd(...)` 的 `-g` 改用它，签名不变。
  - `video.split_frame(au) -> (sps 或 None, pps 或 None, 片 NAL 列表, 是否含 IDR)`
  - `video.StreamTap(directory=None, record=False)`：`.start_epoch()`、`.add(seq, t_out_us, au)`、`.dump(tag) -> .h264 路径或 None`、`.close()`；属性 `.directory`；类常量 `KEEP_US=2000000`、`MAX_DUMPS=5`。

- [ ] **Step 1: 【主控】实机探测 `-g` 取多大才没有周期关键帧**

这一步用测试图源编码，不截屏，但会占一个硬件编码会话约 1 分钟。挑使用者不在意副屏短暂卡顿的时候做，做之前说一声。

Run（WSL）: `WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && bin\ffmpeg.exe -hide_banner -loglevel error -y -f lavfi -i testsrc2=size=1600x1200:rate=60 -t 60 -pix_fmt nv12 -c:v h264_amf -usage ultralowlatency -rc cbr -b:v 15M -maxrate 20M -bf 0 -g 1000000 -bsf:v dump_extra -f h264 .superpowers\gop-probe.h264"`
Expected: 没有输出、返回码 0。

Run（WSL，仓库根目录）: `python3 -c "import re;d=open('.superpowers/gop-probe.h264','rb').read();print(len(re.findall(rb'\x00\x00\x01[\x21\x41\x61\x25\x45\x65][\x80-\xff]',d)),'帧',len(re.findall(rb'\x00\x00\x01[\x25\x45\x65][\x80-\xff]',d)),'个完整帧')"`
Expected: `3600 帧 1 个完整帧`。

判定：
- 结果是 `3600 帧 1 个完整帧`：结论 `GOP = 1000000`。
- ffmpeg 报错，或完整帧多于 1 个：把命令里的 `-g 1000000` 依次换成 `-g 216000`、`-g 36000` 重做，取第一个得到「1 个完整帧」的值。
- 三个值都不行：停下，把 ffmpeg 的报错和三次计数告诉使用者，本任务不派发。

把结论写进 `docs/notes/step2-m1-probe.md`：日期、ffmpeg 版本（9.1 essentials）、三条命令各自的结果（原样）、最后一行 `结论：GOP = <值>`。删掉 `.superpowers/gop-probe.h264`。这份记录随本任务一起提交。

- [ ] **Step 2: 写失败的测试**

`pc/tests/test_stream.py`：

```python
import json
import os
import tempfile
import unittest

from usbscreen import annexb, video

SPS = b"\x00\x00\x00\x01\x67\x64\x00\x2a"
PPS = b"\x00\x00\x00\x01\x68\xee\x3c\x80"
SEI = b"\x00\x00\x01\x06\x05\x01\x80"
IDR = b"\x00\x00\x00\x01\x65\x88\x80\x01"
P1 = b"\x00\x00\x00\x01\x41\x9a\x01"
P2 = b"\x00\x00\x01\x41\x9b\x00"


class NalUnitsTest(unittest.TestCase):
    def test_strips_3_and_4_byte_start_codes(self):
        self.assertEqual(annexb.nal_units(SPS + PPS + SEI + IDR + P2),
                         [SPS[4:], PPS[4:], SEI[3:], IDR[4:], P2[3:]])

    def test_empty_and_garbage(self):
        self.assertEqual(annexb.nal_units(b""), [])
        self.assertEqual(annexb.nal_units(b"\x12\x34"), [])
        self.assertEqual(annexb.nal_units(b"\x00\x00\x01" + P1), [P1[4:]])   # 空 NAL 丢弃


class SplitFrameTest(unittest.TestCase):
    def test_idr_frame_gives_parameter_sets_and_slices_only(self):
        self.assertEqual(video.split_frame(SPS + PPS + SEI + IDR), (SPS[4:], PPS[4:], [IDR[4:]], True))

    def test_p_frame(self):
        self.assertEqual(video.split_frame(P1), (None, None, [P1[4:]], False))

    def test_frame_without_slices(self):
        self.assertEqual(video.split_frame(SEI), (None, None, [], False))


class FfmpegCmdV2Test(unittest.TestCase):
    def test_no_periodic_keyframes_and_fps_parameter(self):
        cmd = video.ffmpeg_cmd("ffmpeg.exe", 1, fps=30)
        joined = " ".join(cmd)
        self.assertIn(f"-g {video.GOP}", joined)
        self.assertGreaterEqual(video.GOP, 36000)   # 至少 10 分钟才可能有一个完整帧，等于没有周期关键帧
        self.assertIn("ddagrab=output_idx=1:framerate=30:draw_mouse=0,hwdownload,format=bgra,format=nv12", joined)
        self.assertIn("-b:v 15M", joined)
        self.assertEqual(cmd[-3:], ["-f", "h264", "pipe:1"])


class StreamTapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.join(self.tmp.name, "dumps")

    def test_without_directory_does_nothing(self):
        tap = video.StreamTap(None, record=True)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        self.assertIsNone(tap.dump("x"))
        tap.close()

    def test_dump_is_first_frame_plus_last_two_seconds(self):
        tap = video.StreamTap(self.dir)
        tap.start_epoch()
        self.assertIsNone(tap.dump("empty"))
        tap.add(0, 0, SPS + PPS + IDR)
        tap.add(1, 1_000_000, P1)
        tap.add(2, 2_500_000, P2)          # 第 0 帧离它超过 2 秒，被挤出环
        path = tap.dump("e1-s2-c-12909")
        self.assertTrue(path.endswith("-e1-s2-c-12909.h264"))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), SPS + PPS + IDR + P1 + P2)
        with open(path[:-5] + ".json", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["frames"], [[1, 1_000_000, len(P1)], [2, 2_500_000, len(P2)]])

    def test_head_not_duplicated_when_still_in_ring(self):
        tap = video.StreamTap(self.dir)
        tap.start_epoch()
        tap.add(0, 0, SPS + PPS + IDR)
        tap.add(1, 10, P1)
        with open(tap.dump("a"), "rb") as f:
            self.assertEqual(f.read(), SPS + PPS + IDR + P1)

    def test_new_epoch_forgets_old_frames(self):
        tap = video.StreamTap(self.dir)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        tap.start_epoch()
        self.assertIsNone(tap.dump("x"))

    def test_record_keeps_full_epoch_and_renames_on_dump(self):
        tap = video.StreamTap(self.dir, record=True)
        tap.start_epoch()
        tap.add(0, 0, SPS + PPS + IDR)
        tap.add(1, 5_000_000, P1)
        path = tap.dump("r")
        with open(path[:-5] + "-full.h264", "rb") as f:
            self.assertEqual(f.read(), SPS + PPS + IDR + P1)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "epoch-current.h264")))
        tap.close()

    def test_keeps_only_five_dumps(self):
        tap = video.StreamTap(self.dir)
        tap.start_epoch()
        tap.add(0, 0, IDR)
        for i in range(7):
            # 文件名里的时间只到秒，用 tag 保证次序
            self.assertIsNotNone(tap.dump(f"n{i}"))
        names = sorted(os.listdir(self.dir))
        self.assertEqual(len([n for n in names if n.endswith(".json")]), 5)
        self.assertEqual(len([n for n in names if n.endswith(".h264")]), 5)
        self.assertTrue(any(n.endswith("-n6.json") for n in names))
        self.assertFalse(any(n.endswith("-n0.json") or n.endswith("-n1.json") for n in names))


if __name__ == "__main__":
    unittest.main()
```

改 `pc/tests/test_video_cmd.py`：把

```python
        self.assertIn("-g 600", joined)
```

改成

```python
        self.assertIn(f"-g {video.GOP}", joined)  # 第 2 步里程碑 1 起不发周期关键帧
```

- [ ] **Step 3: 跑测试，确认失败**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc -p "test_stream.py" -v 2>&1 | tail -8`
Expected: ERROR / FAIL，`AttributeError: module 'usbscreen.annexb' has no attribute 'nal_units'`、`module 'usbscreen.video' has no attribute 'split_frame'` 等。

- [ ] **Step 4: 写实现**

`pc/usbscreen/annexb.py`：在 `def _nal_info(nal):` 的上方插入（中间空两行）：

```python
def nal_units(au):
    """把一帧（含起始码）拆成不带起始码的 NAL 列表；空 NAL 丢弃。"""
    codes = _find_start_codes(au)
    ends = [a for a, _ in codes[1:]] + [len(au)]
    return [bytes(au[a + n:end]) for (a, n), end in zip(codes, ends) if end > a + n]
```

`pc/usbscreen/video.py`，四处改动：

（a）文件开头的导入换成：

```python
import collections
import glob
import json
import os
import re
import subprocess
import threading
import time

from .annexb import AccessUnitSplitter, nal_units
```

（b）在 `def ffmpeg_cmd(` 的上方插入（数值以 `docs/notes/step2-m1-probe.md` 最后一行的结论为准，结论不是 1000000 就填结论里的值）：

```python
GOP = 1000000  # 不发周期关键帧：完整帧只在编码器（重）启动时出现。取值依据见 docs/notes/step2-m1-probe.md
```

（c）`ffmpeg_cmd` 里把 `"-g", str(fps * 10),` 改成 `"-g", str(GOP),`。其余参数一个不动。

（d）在 `class VideoSource:` 的上方插入：

```python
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
                os.makedirs(self.directory, exist_ok=True)
                self._file = open(self._current(), "wb")

    def _close_file(self):
        if self._file is not None:
            self._file.close()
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
                self._file.write(au)

    def dump(self, tag):
        """写盘，返回 .h264 文件路径；没有可写的内容返回 None。tag 进文件名（如 e3-s1234-c-12909）。"""
        with self._lock:
            if self.directory is None or not self._ring:
                return None
            os.makedirs(self.directory, exist_ok=True)
            stem = os.path.join(self.directory, f"decode-error-{time.strftime('%Y%m%d-%H%M%S')}-{tag}")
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
            old = sorted(glob.glob(os.path.join(self.directory, "decode-error-*.json")))[:-self.MAX_DUMPS]
            for j in old:
                for path in glob.glob(j[:-5] + "*"):
                    os.remove(path)
            return stem + ".h264"

    def close(self):
        with self._lock:
            self._close_file()
```

`.gitignore` 末尾加一行：

```
decode-dumps/
```

- [ ] **Step 5: 跑全部测试，确认通过**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -4`
Expected: `OK (skipped=6)`，`test_stream.py` 12 个测试通过，`test_video_cmd.py`、`test_video_source.py`、`test_session.py` 照旧通过。

Run（Windows）: `WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc" 2>&1 | tail -4`
Expected: `OK`。

- [ ] **Step 6: 提交**

```bash
git add docs/notes/step2-m1-probe.md pc/usbscreen/annexb.py pc/usbscreen/video.py pc/tests/test_stream.py pc/tests/test_video_cmd.py .gitignore
git commit -m "Split frames into NAL units, drop periodic keyframes, keep the last 2 s of stream" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 5: 握手与控制连接（心跳请求与应答、对时、光标只发最新）

**Files:**
- Create: `pc/usbscreen/control.py`
- Create: `pc/tests/test_control.py`

**Interfaces:**
- Consumes:
  - 任务 1：`protocol.pack_hello(dict)`、`unpack_hello(payload)`、`pack_bye(reason, text)`、`pack(mtype, *fields)`、`unpack(mtype, payload)`、`MessageReader`、`ProtocolError`、常量 `VERSION HELLO PING PONG CURSOR BYE_VERSION`。
  - 任务 2：`clock.now_us()`、`clock.ClockSync`。
  - 里程碑 0：`measure.SecondStats`（`.add(key, value)`）。
- Produces:
  - `control.HelloTimeout(ConnectionError)`、`control.VersionMismatch(ConnectionError)`（属性 `.remote`）。
  - `control.handshake(sock, role, session_id, build, timeout=1.0) -> (对方握手 dict, MessageReader, 握手之后已收到的消息列表)`
  - `control.ControlChannel(sock, reader, pending, log, handlers: dict, stats: SecondStats, on_second=lambda: None)`：
    - 属性：`.clock`（`ClockSync`，`offset_us` = iPad 时钟 − 电脑时钟）、`.stop`（`threading.Event`）、`.end_reason`、`.paused`、`.handlers`、`.stats`、`.on_second`；类常量 `TIMEOUT = 3.0`、`PING_INTERVAL = 1.0`。
    - 方法：`.send(message: bytes)`、`.end(reason: str)`（幂等）、`.on_move(x, y, visible)`（钩子线程里调用，不阻塞）、`.resend_cursor()`、`.ping(on_pong=None)`、`.skip_rtt_before_next_ping()`、`.run_reader()`、`.run_sender()`（各占一个线程）。
    - 行为：收到心跳请求回应答（带本端收到时刻）；收到应答不回任何东西，只更新对时并往 `stats` 记 `rtt_ms`；每秒发一条心跳请求并调用一次 `on_second`；3 秒没收到任何消息以「心跳超时」结束，`paused` 期间不判；`paused` 期间不发光标。

- [ ] **Step 1: 写失败的测试**

`pc/tests/test_control.py`：

```python
import socket
import threading
import time
import unittest

from usbscreen import control, protocol as p
from usbscreen.measure import SecondStats

IPAD_HELLO = {"protocol": 2, "role": "control", "build": "t", "model": "iPad4,1", "os": "12.5.7",
              "screen": [2048, 1536], "refresh": 60, "wifi_ip": "", "features": []}


def read_msgs(sock, want, timeout=3.0, skip=()):
    """从假 iPad 这头读，直到凑够 want 条（skip 里的类型不算）。"""
    r, out, end = p.MessageReader(), [], time.time() + timeout
    while len(out) < want and time.time() < end:
        sock.settimeout(0.2)
        try:
            data = sock.recv(65536)
        except socket.timeout:
            continue
        if not data:
            break
        out += [m for m in r.feed(data) if m[0] not in skip]
    return out


class HandshakeTest(unittest.TestCase):
    def setUp(self):
        self.pc, self.ipad = socket.socketpair()
        self.addCleanup(self.pc.close)
        self.addCleanup(self.ipad.close)

    def test_sends_hello_and_returns_peer_hello_and_following_messages(self):
        self.ipad.sendall(p.pack_hello(IPAD_HELLO) + p.pack(p.PING, 1, 5) + b"\x05\x00")
        hello, reader, pending = control.handshake(self.pc, p.ROLE_CONTROL, "00112233aabbccdd", "dev")
        self.assertEqual(hello["model"], "iPad4,1")
        self.assertEqual(pending, [(p.PING, p.pack(p.PING, 1, 5)[5:])])
        self.assertEqual(reader.feed(b"\x00\x00\x02{}"), [(p.STATS, b"{}")])   # 半条消息留在 reader 里
        (mtype, payload), = read_msgs(self.ipad, 1)
        self.assertEqual(mtype, p.HELLO)
        self.assertEqual(p.unpack_hello(payload), {"protocol": 2, "role": "control", "session": "00112233aabbccdd",
                                                   "build": "dev", "features": []})

    def test_old_app_without_hello_times_out(self):
        t0 = time.time()
        with self.assertRaises(control.HelloTimeout):
            control.handshake(self.pc, p.ROLE_CONTROL, "s", "dev", timeout=0.2)
        self.assertLess(time.time() - t0, 1.0)

    def test_first_message_not_hello(self):
        self.ipad.sendall(p.encode(p.STATS, b"{}"))
        with self.assertRaises(p.ProtocolError):
            control.handshake(self.pc, p.ROLE_CONTROL, "s", "dev")

    def test_version_mismatch_says_bye(self):
        self.ipad.sendall(p.pack_hello(dict(IPAD_HELLO, protocol=3)))
        with self.assertRaises(control.VersionMismatch) as cm:
            control.handshake(self.pc, p.ROLE_CONTROL, "s", "dev")
        self.assertEqual(cm.exception.remote, 3)
        msgs = read_msgs(self.ipad, 2)
        self.assertEqual(p.unpack_bye(msgs[1][1])[0], p.BYE_VERSION)

    def test_peer_closes_before_hello(self):
        self.ipad.close()
        with self.assertRaises(ConnectionError):
            control.handshake(self.pc, p.ROLE_CONTROL, "s", "dev")


class ChannelTest(unittest.TestCase):
    def setUp(self):
        self.pc, self.ipad = socket.socketpair()
        self.logs, self.got, self.stats, self.seconds = [], [], SecondStats(), []
        handlers = {p.STATS: lambda b: self.got.append(("stats", b)), p.ACK: lambda b: p.unpack(p.ACK, b)}
        self.ch = control.ControlChannel(self.pc, p.MessageReader(), [], self.logs.append, handlers, self.stats,
                                         on_second=lambda: self.seconds.append(1))
        self.threads = [threading.Thread(target=self.ch.run_reader), threading.Thread(target=self.ch.run_sender)]

    def start(self):
        for t in self.threads:
            t.start()

    def tearDown(self):
        self.ch.end("测试结束")
        for t in self.threads:
            if t.ident is not None:
                t.join(3)
        self.pc.close()
        self.ipad.close()

    def test_ping_gets_pong_with_receive_time_and_pong_gets_nothing(self):
        self.start()
        first = read_msgs(self.ipad, 1)                       # 电脑自己的第一条心跳请求
        self.assertEqual(first[0][0], p.PING)
        self.ipad.sendall(p.pack(p.PING, 9, 1234))
        (mtype, payload), = read_msgs(self.ipad, 1, skip=(p.PING,))
        seq, t, t_rx = p.unpack(p.PONG, payload)
        self.assertEqual((mtype, seq, t), (p.PONG, 9, 1234))
        self.assertGreater(t_rx, 0)
        self.ipad.sendall(p.pack(p.PONG, 99, 1, 2))           # 应答不引出任何东西
        self.assertEqual(read_msgs(self.ipad, 1, timeout=0.4, skip=(p.PING,)), [])

    def test_pings_every_second_and_pong_feeds_clock_and_rtt(self):
        self.ch.PING_INTERVAL = 0.1
        self.start()
        (_, payload), = read_msgs(self.ipad, 1)
        seq, t = p.unpack(p.PING, payload)
        self.assertEqual(seq, 1)
        self.ipad.sendall(p.pack(p.PONG, seq, t, t + 7_000_000))
        time.sleep(0.3)
        self.assertAlmostEqual(self.ch.clock.offset_us, 7_000_000, delta=200_000)
        self.assertEqual(len(self.stats.take()["rtt_ms"]), 1)
        self.assertGreaterEqual(len(self.seconds), 2)

    def test_ping_callback_and_rtt_skip(self):
        self.ch.PING_INTERVAL = 60
        self.start()
        read_msgs(self.ipad, 1)
        self.ch.skip_rtt_before_next_ping()
        self.ipad.sendall(p.pack(p.PONG, 1, 0, 0))            # 暂停前发的那条：不计入往返
        fired = threading.Event()
        self.ch.ping(on_pong=fired.set)
        (_, payload), = read_msgs(self.ipad, 1)
        seq, t = p.unpack(p.PING, payload)
        self.ipad.sendall(p.pack(p.PONG, seq, t, t))
        self.assertTrue(fired.wait(2))
        self.assertEqual(len(self.stats.take().get("rtt_ms", [])), 1)

    def test_cursor_latest_wins_with_timestamp_and_not_while_paused(self):
        self.ch.PING_INTERVAL = 60
        self.start()
        read_msgs(self.ipad, 1)
        self.ch.paused = True
        self.ch.on_move(0.1, 0.2, True)
        self.assertEqual(read_msgs(self.ipad, 1, timeout=0.3), [])
        self.ch.on_move(0.3, 0.4, False)
        self.ch.paused = False
        self.ch.resend_cursor()
        (mtype, payload), = read_msgs(self.ipad, 1)
        x, y, visible, t = p.unpack(p.CURSOR, payload)
        self.assertEqual((mtype, round(x, 3), round(y, 3), visible), (p.CURSOR, 0.3, 0.4, 0))
        self.assertGreater(t, 0)

    def test_on_move_never_blocks_even_when_send_lock_is_held(self):
        with self.ch._lock:
            t0 = time.perf_counter()
            self.ch.on_move(0.5, 0.5, True)
            self.assertLess(time.perf_counter() - t0, 0.05)

    def test_handlers_get_messages_unknown_types_skipped_bad_payload_logged(self):
        self.start()
        self.ipad.sendall(p.encode(200, b"future") + p.encode(p.ACK, b"\x00") + p.encode(p.STATS, b"{}"))
        time.sleep(0.3)
        self.assertEqual(self.got, [("stats", b"{}")])
        self.assertTrue(any("类型 12" in l and "已忽略" in l for l in self.logs))
        self.assertFalse(self.ch.stop.is_set())

    def test_three_seconds_of_silence_ends_with_reason_but_not_while_paused(self):
        self.ch.TIMEOUT = 0.3
        self.ch.PING_INTERVAL = 60
        self.ch.paused = True
        self.start()
        time.sleep(0.8)
        self.assertFalse(self.ch.stop.is_set())
        self.ch.paused = False
        self.assertTrue(self.ch.stop.wait(2))
        self.assertIn("心跳超时", self.ch.end_reason)

    def test_peer_close_ends_promptly(self):
        self.start()
        t0 = time.time()
        self.ipad.close()
        self.assertTrue(self.ch.stop.wait(2))
        self.assertLess(time.time() - t0, 1.0)
        self.assertRegex(self.ch.end_reason, "关闭了控制连接|读取中断|发送失败")  # 对端带着未读数据关闭时系统报的是连接重置

    def test_oversized_message_ends_with_protocol_reason(self):
        self.start()
        self.ipad.sendall(b"\x05" + (p.MAX_LEN + 1).to_bytes(4, "big"))
        self.assertTrue(self.ch.stop.wait(2))
        self.assertIn("不符合协议", self.ch.end_reason)

    def test_handler_exception_ends_with_reason(self):
        self.ch.handlers[p.RESUME] = lambda b: 1 / 0
        self.start()
        self.ipad.sendall(p.encode(p.RESUME))
        self.assertTrue(self.ch.stop.wait(2))
        self.assertIn("ZeroDivisionError", self.ch.end_reason)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试，确认失败**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc -p "test_control.py" -v 2>&1 | tail -5`
Expected: ERROR，`ImportError: cannot import name 'control'`。

- [ ] **Step 3: 写实现**

`pc/usbscreen/control.py`：

```python
"""握手，以及控制连接：心跳请求与应答、对时、光标（只发最新位置）、把其余消息分发给会话。"""
import socket
import threading
import time

from . import protocol
from .clock import ClockSync, now_us


class HelloTimeout(ConnectionError):
    """等不到对方的握手：iPad 上是没有握手的旧版 App。"""


class VersionMismatch(ConnectionError):
    def __init__(self, remote):
        super().__init__(f"协议版本不一致：电脑 {protocol.VERSION}，iPad {remote}")
        self.remote = remote


def handshake(sock, role, session_id, build, timeout=1.0):
    """连上后先发本端握手，再等对方握手（最多 timeout 秒）。

    返回 (对方握手的字典, MessageReader, 握手之后已经收到的消息列表)；调用方接着用这个 reader 读后面的字节。
    等不到抛 HelloTimeout；第一条消息不是握手抛 ProtocolError；版本不一致先发「再见」再抛 VersionMismatch。
    """
    sock.sendall(protocol.pack_hello({"protocol": protocol.VERSION, "role": role, "session": session_id,
                                      "build": build, "features": []}))
    reader, pending = protocol.MessageReader(), []
    deadline = time.monotonic() + timeout
    while not pending:
        left = deadline - time.monotonic()
        if left <= 0:
            raise HelloTimeout(f"{timeout:g} 秒内没有收到握手")
        sock.settimeout(left)
        try:
            data = sock.recv(65536)
        except socket.timeout:
            raise HelloTimeout(f"{timeout:g} 秒内没有收到握手") from None
        if not data:
            raise ConnectionError("握手前连接被关闭")
        pending = reader.feed(data)
    mtype, payload = pending[0]
    if mtype != protocol.HELLO:
        raise protocol.ProtocolError(f"第一条消息不是握手，而是类型 {mtype}")
    hello = protocol.unpack_hello(payload)
    if hello.get("protocol") != protocol.VERSION:
        try:
            sock.sendall(protocol.pack_bye(protocol.BYE_VERSION, "协议版本不一致"))
        except OSError:
            pass
        raise VersionMismatch(hello.get("protocol"))
    return hello, reader, pending[1:]


class ControlChannel:
    """控制连接。两个线程：run_reader（读）和 run_sender（光标 + 每秒心跳 + 每秒回调）。

    handlers：{消息类型: 函数(内容)}，心跳之外的消息交给它；没登记的类型跳过。
    stats：SecondStats，往里记心跳往返 rtt_ms。on_second：每秒在发送线程里调用一次。
    """

    TIMEOUT = 3.0        # 这么久没收到任何消息就判定断线（暂停期间不判）
    PING_INTERVAL = 1.0

    def __init__(self, sock, reader, pending, log, handlers, stats, on_second=lambda: None):
        self.sock, self.log, self.handlers, self.stats, self.on_second = sock, log, handlers, stats, on_second
        self._reader, self._pending = reader, pending
        self.clock = ClockSync()          # offset_us = iPad 时钟 − 电脑时钟
        self.stop = threading.Event()
        self.end_reason = None
        self.paused = False               # iPad 说了「暂停」：不发光标、不判心跳超时
        self._lock = threading.Lock()     # 只保护这条连接的发送；消息都只有几十字节
        self._pos = None                  # (x, y, visible, 钩子回调时刻)；后到覆盖先到
        self._wake = threading.Event()
        self._ping_seq = 0
        self._rtt_from = 0                # 序号小于它的心跳不计入往返统计（暂停期间发的）
        self._watch = {}                  # 心跳序号 -> 收到应答时调用一次的函数

    def send(self, message):
        with self._lock:
            self.sock.sendall(message)

    def end(self, reason):
        """结束这条连接（幂等）；第一个原因记下来。"""
        if not self.stop.is_set():
            self.end_reason = reason
            self.stop.set()
            self._wake.set()
            try:
                self.sock.shutdown(socket.SHUT_RDWR)  # 唤醒阻塞在 recv 的读线程
            except OSError:
                pass

    def on_move(self, x, y, visible):
        """在鼠标钩子线程里调用，绝不阻塞、绝不发送：只存最新位置。"""
        self._pos = (x, y, 1 if visible else 0, now_us())
        self._wake.set()

    def resend_cursor(self):
        """恢复之后：把当前位置再发一次。"""
        self._wake.set()

    def ping(self, on_pong=None):
        """立刻发一条心跳请求；on_pong 在收到它的应答时调用一次（读线程里）。"""
        with self._lock:
            self._ping_seq += 1
            seq = self._ping_seq
            if on_pong is not None:
                self._watch[seq] = on_pong
            self.sock.sendall(protocol.pack(protocol.PING, seq, now_us()))

    def skip_rtt_before_next_ping(self):
        """暂停期间发的心跳要等 iPad 回来才被应答，往返时间没有意义：从下一条起才计入统计。"""
        self._rtt_from = self._ping_seq + 1

    def run_sender(self):
        next_ping = time.monotonic()
        try:
            while not self.stop.is_set():
                if self._wake.wait(max(0.0, next_ping - time.monotonic())):
                    self._wake.clear()
                    pos = self._pos
                    if pos is not None and not self.paused and not self.stop.is_set():
                        self.send(protocol.pack(protocol.CURSOR, *pos))
                if time.monotonic() >= next_ping:
                    next_ping = time.monotonic() + self.PING_INTERVAL
                    self.ping()
                    self.on_second()
        except OSError as e:
            self.end(f"控制连接发送失败：{e!r}")

    def run_reader(self):
        try:
            self.sock.settimeout(self.TIMEOUT)
            for mtype, payload in self._pending:
                self._dispatch(mtype, payload)
            while not self.stop.is_set():
                try:
                    data = self.sock.recv(65536)
                except socket.timeout:
                    if self.paused:
                        continue
                    self.end(f"心跳超时：{self.TIMEOUT:g} 秒没有收到 iPad 的任何消息")
                    break
                if not data:
                    self.end("iPad 关闭了控制连接")
                    break
                for mtype, payload in self._reader.feed(data):
                    self._dispatch(mtype, payload)
        except protocol.ProtocolError as e:
            self.end(f"控制连接上的字节不符合协议：{e}")
        except OSError as e:
            self.end(f"控制连接读取中断：{e!r}")
        except Exception as e:  # 处理函数里的意外错误也要让会话结束并留下原因，不能悄悄死掉读线程
            self.end(f"处理控制消息时出错：{e!r}")

    def _dispatch(self, mtype, payload):
        try:
            if mtype == protocol.PING:
                seq, t = protocol.unpack(protocol.PING, payload)
                self.send(protocol.pack(protocol.PONG, seq, t, now_us()))
            elif mtype == protocol.PONG:  # 应答不引出任何东西
                seq, t, t_rx = protocol.unpack(protocol.PONG, payload)
                rtt = self.clock.on_pong(t, t_rx, now_us())
                if rtt is not None and seq >= self._rtt_from:
                    self.stats.add("rtt_ms", round(rtt / 1000, 2))
                cb = self._watch.pop(seq, None)
                if cb is not None:
                    cb()
            elif mtype in self.handlers:
                self.handlers[mtype](payload)
        except protocol.ProtocolError as e:
            self.log(f"控制消息（类型 {mtype}）内容不合法，已忽略：{e}")
```

- [ ] **Step 4: 跑测试，确认通过**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc -p "test_control.py" -v 2>&1 | tail -4`
Expected: `Ran 15 tests`，`OK`。连跑 3 遍都要通过（这些测试带线程和超时，不能偶发失败）。

Run（Windows，全量）: `WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc" 2>&1 | tail -4`
Expected: `OK`。

- [ ] **Step 5: 提交**

```bash
git add pc/usbscreen/control.py pc/tests/test_control.py
git commit -m "Handshake and control channel: heartbeat request/reply, clock sync, latest-wins cursor" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 6: 会话——画面连接、世代、背压与重新对齐、暂停与恢复

**Files:**
- Modify: `pc/usbscreen/session.py`（整个文件替换）
- Modify: `pc/tests/test_session.py`（整个文件替换）
- Modify: `pc/usbscreen/protocol.py`（删掉遗留的 `cursor_payload`）
- Modify: `pc/tests/test_protocol.py`（删掉 `test_cursor_payload`）

**Interfaces:**
- Consumes:
  - 任务 1：`protocol` 的全部编码解码函数和常量。
  - 任务 2：`backpressure.Backpressure`、`backpressure.FpsPolicy`、`clock.now_us`。
  - 任务 4：`video.split_frame(au)`、`video.StreamTap`、`video.VideoSource`（`.frames()`、`.close()`、`.returncode`、`.stderr_tail()`）。
  - 任务 5：`control.handshake(...)`、`control.ControlChannel`、`control.HelloTimeout`、`control.VersionMismatch`。
  - 里程碑 0：`measure.SecondStats`；钩子签名 `hook(rect, on_move, stop, on_delay)`。
- Produces:
  - `session.run_session(open_conn, video_cmd, rect, log, *, hook=None, source_factory=video.VideoSource, size=(1600, 1200), build="dev", tap=None, probe=None) -> "old-app" | "version" | "done" | "ended"`
    - `open_conn() -> socket`：每调用一次返回一条连到 iPad 27100 的新连接（控制连接一条，每个世代的画面连接各一条）。
    - `video_cmd(fps: int) -> list[str]`：ffmpeg 命令行。
    - `probe`（可选，鸭子类型，任务 7 的 `LatencyProbe` 满足）：`.on_frame(seq, t_out_us, size)`、`.on_result(seq, luma, t_recv, t_decoded, t_present, offset_us)`、属性 `.done`。给了 `probe` 时，握手完成后在控制连接上发 `MEASURE`（模式 1）；`probe.done` 为真后以「测量完成」结束并返回 `"done"`。
  - `session.Session`（测试和任务 7 用到的成员）：`.epoch`、`.realigns`、`.paused`、`.cut(kind, text, epoch=None)`、`.video_loop()`。
  - 日志里的固定写法（任务 7 的汇总和任务 13 的验收靠它们）：
    - `握手完成，会话 <id>，iPad：{…}`
    - `连接：光标确认 N ms` / `连接：首帧显示 N ms（世代 E seq S）`；握手里带 `active_ms` 时标签是 `连接（iPad 回到前台已 A ms）`
    - `恢复：光标确认 N ms` / `恢复：首帧显示 N ms（世代 E seq S）`
    - `iPad 暂停（原因 R）：停画面，保持控制连接` / `iPad 恢复`
    - `iPad 要完整帧：reason=R code=C 世代=E 已发到 seq=S 已确认到 seq=A`、`出错前的码流已存到 <路径>`
    - `重新对齐（第 N 次）：<原因>`、`重启编码器：<原因>`（降帧率、升回帧率，不算重新对齐）
    - `世代 E：F 帧，启动到首帧 N ms`
    - `画面源自行结束：returncode=…`（只在没人叫停、ffmpeg 自己退出时写）
    - `会话结束：<原因>`
    - `PC {json}`：键 `bytes`、`send_ms`、`unacked`、`out2present_ms`、`rtt_ms`、`hook_ms`、`hook_cb_us`

设计要点（实施者照着代码写，不要自行改结构）：

- 一个世代 = 一条画面连接 + 一个编码器进程。`Session.cut()` 是唯一的「叫停当前世代」入口，幂等、不阻塞，任何线程都能调；它关掉编码器和画面连接，把读帧线程和发送线程都唤醒。
- 画面发送线程用非阻塞写。写不进去时把 `_blocked` 置真；这时编码器又出了新帧，就记一次「溢出」。这就是规格说的「待发槽里上一帧还没发完下一帧又来了」。
- 「光标确认」的量法：恢复（或连上）后先重发光标，紧跟着发一条心跳请求；控制连接是按序的，这条心跳的应答回来，说明 iPad 已经处理过前面那条光标。
- 暂停期间不判心跳超时（App 挂起后不会回任何消息，这不算断线）；连接真断了由系统报错发现。

- [ ] **Step 1: 写失败的测试**

`pc/tests/test_session.py` 整个文件替换为：

```python
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

from usbscreen import protocol as p
from usbscreen import session, video

SPS = b"\x00\x00\x00\x01\x67\x64\x00\x2a"
PPS = b"\x00\x00\x00\x01\x68\xee\x3c\x80"
IDR = b"\x00\x00\x00\x01\x65\x88\x80\x01"
P1 = b"\x00\x00\x00\x01\x41\x9a\x01"


def fake_hook(rect, on_move, stop, on_delay=None):
    stop.wait()


class FakeSource:
    """假的画面源：先吐一个完整帧，再每 interval 秒吐一个 P 帧，直到被 close。"""
    created = []
    interval = 0.01
    pad = 0          # 每个 P 帧额外垫多少字节
    limit = None     # 吐够这么多帧就自己结束（模拟 ffmpeg 退出）
    returncode = None

    def __init__(self, cmd):
        self.cmd, self.closed, self.ev = cmd, False, threading.Event()
        FakeSource.created.append(self)

    def frames(self):
        yield SPS + PPS + IDR
        n = 1
        while not self.ev.wait(self.interval):
            if self.limit is not None and n >= self.limit:
                self.returncode = 3
                return
            yield P1 + b"\xaa" * self.pad
            n += 1

    def close(self):
        self.closed = True
        self.ev.set()

    def stderr_tail(self):
        return "AMF boom"


class FakeIpad:
    """假的 iPad：监听一个本机端口，每个连接读握手、回握手，按 role 归类。"""

    def __init__(self, say_hello=True, version=2, hello_extra=None):
        self.say_hello, self.version, self.hello_extra = say_hello, version, hello_extra or {}
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.addr = self.srv.getsockname()
        self.cond = threading.Condition()
        self.hellos, self.controls, self.videos = [], [], []   # 后两个是 [(连接, MessageReader)]
        threading.Thread(target=self._accept, daemon=True).start()

    def open_conn(self):
        s = socket.create_connection(self.addr, timeout=3)
        s.settimeout(None)
        return s

    def _accept(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._greet, args=(conn,), daemon=True).start()

    def _greet(self, conn):
        r = p.MessageReader()
        msgs = read(conn, r, 1)
        if not msgs or msgs[0][0] != p.HELLO:
            return
        hello = p.unpack_hello(msgs[0][1])
        if self.say_hello:
            conn.sendall(p.pack_hello(dict({"protocol": self.version, "role": hello["role"], "build": "t",
                                            "model": "iPad4,1", "os": "12.5.7", "screen": [2048, 1536],
                                            "refresh": 60, "wifi_ip": "", "features": []}, **self.hello_extra)))
        with self.cond:
            self.hellos.append(hello)
            (self.controls if hello["role"] == "control" else self.videos).append((conn, r))
            self.cond.notify_all()

    def wait(self, kind, n, timeout=5):
        """等到第 n 条（从 1 数）控制 / 画面连接出现，返回 (连接, reader)。"""
        lst = self.controls if kind == "control" else self.videos
        with self.cond:
            if not self.cond.wait_for(lambda: len(lst) >= n, timeout):
                raise AssertionError(f"等不到第 {n} 条 {kind} 连接")
            return lst[n - 1]

    def close(self):
        self.srv.close()
        for conn, _ in self.controls + self.videos:
            try:
                conn.close()
            except OSError:
                pass


def read(conn, reader, want, timeout=5.0, only=None):
    """读到凑够 want 条消息（only 给定时只数这些类型）；对端关闭就提前返回。"""
    out, end = [], time.time() + timeout
    while len(out) < want and time.time() < end:
        conn.settimeout(0.2)
        try:
            data = conn.recv(65536)
        except socket.timeout:
            continue
        except OSError:
            break
        if not data:
            break
        out += [m for m in reader.feed(data) if only is None or m[0] in only]
    return out


def closed(conn, timeout=3.0):
    """对端是否在 timeout 内关掉了这条连接。"""
    end = time.time() + timeout
    while time.time() < end:
        conn.settimeout(0.2)
        try:
            if not conn.recv(65536):
                return True
        except socket.timeout:
            continue
        except OSError:
            return True
    return False


class Base(unittest.TestCase):
    ipad_args = {}

    def setUp(self):
        FakeSource.created, FakeSource.interval, FakeSource.pad, FakeSource.limit = [], 0.01, 0, None
        self.ipad = FakeIpad(**self.ipad_args)
        self.logs, self.result, self.cmds = [], [], []
        self.tmp = tempfile.TemporaryDirectory()
        self.tap = video.StreamTap(os.path.join(self.tmp.name, "dumps"))
        self.acking = threading.Event()
        self.t = None

    def video_cmd(self, fps):
        self.cmds.append(fps)
        return ["fake", str(fps)]

    def start(self, **kw):
        def run():
            self.result.append(session.run_session(self.ipad.open_conn, self.video_cmd, (0, 0, 1600, 1200),
                                                   self.logs.append, hook=kw.pop("hook", fake_hook),
                                                   source_factory=FakeSource, tap=self.tap, **kw))
        self.t = threading.Thread(target=run)
        self.t.start()

    def tearDown(self):
        self.acking.set()
        self.ipad.close()
        if self.t is not None:
            self.t.join(5)
            self.assertFalse(self.t.is_alive(), "会话线程没有结束")
        self.assertTrue(all(s.closed for s in FakeSource.created), "有画面源没被关闭")
        self.tmp.cleanup()

    def ack_all(self, n):
        """后台线程：读第 n 条画面连接上的帧，逐帧在控制连接上回报。"""
        ctl, _ = self.ipad.wait("control", 1)
        vconn, vreader = self.ipad.wait("video", n)

        def loop():
            while not self.acking.is_set():
                for mtype, payload in read(vconn, vreader, 1, timeout=0.2, only=(p.VIDEO,)):
                    epoch, seq = p.unpack_frame(payload)[:2]
                    try:
                        ctl.sendall(p.pack(p.ACK, epoch, seq, 1, 2, 3))
                    except OSError:
                        return
        threading.Thread(target=loop, daemon=True).start()

    def log_text(self):
        return "\n".join(self.logs)

    def wait_log(self, text, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            if text in self.log_text():
                return True
            time.sleep(0.02)
        return False


class HandshakeAndStreamTest(Base):
    def test_two_connections_same_session_config_then_numbered_frames(self):
        self.start()
        self.ipad.wait("control", 1)
        vconn, vreader = self.ipad.wait("video", 1)
        ctl_hello, video_hello = self.ipad.hellos[0], self.ipad.hellos[1]
        self.assertEqual((ctl_hello["protocol"], ctl_hello["role"], video_hello["role"]), (2, "control", "video"))
        self.assertEqual(len(ctl_hello["session"]), 16)
        self.assertEqual(video_hello["session"], ctl_hello["session"])
        msgs = read(vconn, vreader, 4)
        self.assertEqual([m[0] for m in msgs[:4]], [p.CONFIG, p.VIDEO, p.VIDEO, p.VIDEO])
        self.assertEqual(p.unpack_config(msgs[0][1]), (1, 1600, 1200, 60, 0, 0, SPS[4:], PPS[4:]))
        f0, f1, f2 = (p.unpack_frame(m[1]) for m in msgs[1:4])
        self.assertEqual((f0[0], f0[1], f0[2], f0[5]), (1, 0, p.FLAG_IDR, [IDR[4:]]))   # 第一帧是完整帧，不带参数集
        self.assertEqual((f1[1], f1[2], f1[5]), (1, 0, [P1[4:]]))
        self.assertEqual(f2[1], 2)
        self.assertGreater(f1[3], 0)                                                    # t_out
        self.assertEqual(self.cmds, [60])

    def test_control_connection_carries_ping_cursor_and_no_video(self):
        def hook(rect, on_move, stop, on_delay=None):
            on_delay(2)
            on_move(0.25, 0.5, True)
            stop.wait()

        self.start(hook=hook)
        ctl, reader = self.ipad.wait("control", 1)
        msgs = read(ctl, reader, 3, timeout=2)
        types = {m[0] for m in msgs}
        self.assertTrue({p.PING, p.CURSOR} <= types, types)
        self.assertNotIn(p.VIDEO, types)
        x, y, visible, t = p.unpack(p.CURSOR, next(m[1] for m in msgs if m[0] == p.CURSOR))
        self.assertEqual((x, y, visible), (0.25, 0.5, 1))

    def test_first_frame_timing_and_pc_stats_lines_logged(self):
        self.start()
        self.ack_all(1)
        self.assertTrue(self.wait_log("连接：首帧显示"))
        self.assertTrue(self.wait_log("世代 1：60 帧，启动到首帧"))
        self.assertTrue(self.wait_log("PC {", timeout=3))
        line = next(l for l in self.logs if l.startswith("PC {"))
        d = json.loads(line[3:])
        self.assertTrue({"bytes", "send_ms", "unacked"} <= set(d), d)

    def test_active_age_from_hello_is_logged(self):
        self.ipad.hello_extra = {"active_ms": 180}
        self.start()
        self.ack_all(1)
        self.assertTrue(self.wait_log("连接（iPad 回到前台已 180 ms）：首帧显示"))

    def test_stats_logged_and_bad_stats_ignored(self):
        self.start()
        ctl, _ = self.ipad.wait("control", 1)
        ctl.sendall(p.encode(p.STATS, b"{not json") + p.encode(p.STATS, json.dumps({"decode_fps": 59}).encode()))
        self.assertTrue(self.wait_log("iPad {'decode_fps': 59}"))
        self.assertIn("STATS 不是合法 JSON", self.log_text())
        self.assertTrue(self.t.is_alive())


class OldAppTest(Base):
    ipad_args = {"say_hello": False}

    def test_no_hello_within_one_second_returns_old_app(self):
        t0 = time.time()
        self.start()
        self.t.join(3)
        self.assertEqual(self.result, ["old-app"])
        self.assertLess(time.time() - t0, 2.5)
        self.assertEqual(FakeSource.created, [])      # 没建画面连接、没起编码器
        self.assertEqual(len(self.ipad.hellos), 1)


class VersionTest(Base):
    ipad_args = {"version": 3}

    def test_newer_ipad_returns_version_and_no_video(self):
        self.start()
        self.t.join(3)
        self.assertEqual(self.result, ["version"])
        self.assertIn("协议版本不一致：电脑 2，iPad 3，请更新电脑端", self.log_text())
        self.assertEqual(FakeSource.created, [])


class LifecycleTest(Base):
    def test_pause_stops_video_keeps_control_then_resume_restarts_with_new_epoch(self):
        self.start()
        ctl, creader = self.ipad.wait("control", 1)
        v1, r1 = self.ipad.wait("video", 1)
        read(v1, r1, 2)
        ctl.sendall(p.pack(p.PAUSE, p.PAUSE_BACKGROUND))
        self.assertTrue(closed(v1))                               # 画面连接被电脑关掉
        self.assertTrue(self.wait_log("iPad 暂停（原因 1）"))
        self.assertTrue(FakeSource.created[0].closed)
        time.sleep(0.5)
        self.assertEqual(len(FakeSource.created), 1)              # 暂停期间不起编码器
        self.assertEqual(len(self.ipad.videos), 1)
        self.assertTrue(self.t.is_alive())
        self.assertTrue(any(m[0] == p.PING for m in read(ctl, creader, 50, timeout=1.5)))   # 心跳继续
        ctl.sendall(p.encode(p.RESUME))
        v2, r2 = self.ipad.wait("video", 2)
        msgs = read(v2, r2, 2)
        self.assertEqual(p.unpack_config(msgs[0][1])[0], 2)       # 世代加一
        self.assertEqual(p.unpack_frame(msgs[1][1])[:3], (2, 0, p.FLAG_IDR))
        ctl.sendall(p.pack(p.ACK, 2, 0, 1, 2, 3))
        self.assertTrue(self.wait_log("恢复：首帧显示"))
        self.assertNotIn("重新对齐", self.log_text())
        self.assertNotIn("画面源自行结束", self.log_text())

    def test_resume_answers_ping_so_cursor_confirmation_is_logged(self):
        self.start()
        ctl, creader = self.ipad.wait("control", 1)
        self.ipad.wait("video", 1)
        ctl.sendall(p.pack(p.PAUSE, 1))
        self.assertTrue(self.wait_log("iPad 暂停"))
        read(ctl, creader, 50, timeout=0.3)                       # 清掉之前的消息
        ctl.sendall(p.encode(p.RESUME))
        end = time.time() + 3
        while time.time() < end and "恢复：光标确认" not in self.log_text():
            for mtype, payload in read(ctl, creader, 1, timeout=0.2, only=(p.PING,)):
                seq, t = p.unpack(p.PING, payload)
                ctl.sendall(p.pack(p.PONG, seq, t, t))
        self.assertIn("恢复：光标确认", self.log_text())

    def test_peer_close_ends_promptly_without_false_ffmpeg_log(self):
        self.start()
        ctl, _ = self.ipad.wait("control", 1)
        self.ipad.wait("video", 1)
        t0 = time.time()
        ctl.close()
        self.t.join(3)
        self.assertFalse(self.t.is_alive())
        self.assertLess(time.time() - t0, 2)
        self.assertEqual(self.result, ["ended"])
        self.assertIn("会话结束：", self.log_text())
        self.assertNotIn("画面源自行结束", self.log_text())

    def test_bye_from_ipad_ends_session_with_reason(self):
        self.start()
        ctl, _ = self.ipad.wait("control", 1)
        ctl.sendall(p.pack_bye(p.BYE_REPLACED, "被新会话顶掉"))
        self.t.join(3)
        self.assertIn("iPad 说再见：reason=2 被新会话顶掉", self.log_text())


class BackpressureTest(Base):
    def test_acked_stream_never_realigns(self):
        self.start()
        self.ack_all(1)
        time.sleep(1.2)
        self.assertEqual(len(self.ipad.videos), 1)
        self.assertNotIn("重新对齐", self.log_text())

    def test_unacked_frames_trigger_realign_with_new_connection_and_epoch(self):
        self.start()
        ctl, _ = self.ipad.wait("control", 1)
        v1, r1 = self.ipad.wait("video", 1)       # 读帧但不回报
        threading.Thread(target=read, args=(v1, r1, 10 ** 6, 3), daemon=True).start()
        v2, r2 = self.ipad.wait("video", 2, timeout=3)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）：未确认帧数"))
        self.assertTrue(FakeSource.created[0].closed)
        msgs = read(v2, r2, 2)
        self.assertEqual(p.unpack_config(msgs[0][1])[0], 2)
        self.assertEqual(p.unpack_frame(msgs[1][1])[:3], (2, 0, p.FLAG_IDR))
        self.assertTrue(self.t.is_alive())        # 控制连接没断
        self.assertNotIn("画面源自行结束", self.log_text())

    def test_blocked_video_connection_triggers_realign(self):
        FakeSource.pad, FakeSource.interval = 256 * 1024, 0.005
        self.start()
        self.ipad.wait("control", 1)
        self.ipad.wait("video", 1)                # 完全不读：系统缓冲很快写满
        self.ipad.wait("video", 2, timeout=5)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）"))

    def test_video_connection_drop_realigns_but_control_survives(self):
        self.start()
        self.ack_all(1)
        v1, _ = self.ipad.wait("video", 1)
        time.sleep(0.2)
        self.acking.set()
        v1.close()
        self.ipad.wait("video", 2, timeout=3)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）"))
        self.assertTrue(self.t.is_alive())


class KeyframeRequestTest(Base):
    def test_request_for_current_epoch_dumps_stream_and_realigns(self):
        self.start()
        self.ack_all(1)
        ctl, _ = self.ipad.wait("control", 1)
        self.assertTrue(self.wait_log("连接：首帧显示"))
        ctl.sendall(p.pack(p.KEYFRAME, p.KF_DECODE_ERROR, -12909, 1))
        self.ipad.wait("video", 2, timeout=3)
        self.assertTrue(self.wait_log("重新对齐（第 1 次）：iPad 要完整帧（reason=1 code=-12909）"))
        self.assertIn("出错前的码流已存到", self.log_text())
        names = os.listdir(self.tap.directory)
        self.assertTrue(any(n.endswith(".h264") and "-c-12909" in n for n in names), names)

    def test_request_for_old_epoch_is_ignored(self):
        self.start()
        self.ack_all(1)
        ctl, _ = self.ipad.wait("control", 1)
        ctl.sendall(p.pack(p.KEYFRAME, p.KF_NO_FRAMES, 0, 7))
        self.assertTrue(self.wait_log("忽略过期的完整帧请求：世代 7，当前 1"))
        time.sleep(0.3)
        self.assertEqual(len(self.ipad.videos), 1)


class EncoderExitTest(Base):
    def test_exit_is_logged_with_returncode_and_restarted_at_most_once_per_second(self):
        FakeSource.limit = 3
        self.start()
        self.ack_all(1)
        self.assertTrue(self.wait_log("画面源自行结束：returncode=3\nAMF boom"))
        t0 = time.time()
        self.ipad.wait("video", 2, timeout=3)
        time.sleep(0.5)
        self.assertLessEqual(len(FakeSource.created), 2)
        self.assertGreater(time.time() - t0, 0.4)
        self.assertNotIn("重新对齐", self.log_text())


class FpsDownshiftTest(Base):
    def test_serious_thermal_restarts_encoder_at_30(self):
        self.start()
        self.ack_all(1)
        ctl, _ = self.ipad.wait("control", 1)
        ctl.sendall(p.encode(p.STATS, json.dumps({"inflight_max": 1, "thermal": 2}).encode()))
        v2, r2 = self.ipad.wait("video", 2, timeout=3)
        self.assertEqual(p.unpack_config(read(v2, r2, 1)[0][1])[3], 30)
        self.assertEqual(self.cmds, [60, 30])
        self.assertTrue(self.wait_log("重启编码器：iPad 发热状态 2，帧率降到 30"))
        self.assertNotIn("重新对齐", self.log_text())


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试，确认失败**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc -p "test_session.py" -v 2>&1 | tail -6`
Expected: 全部 ERROR，`AttributeError: module 'usbscreen.session' has no attribute 'run_session'`。

- [ ] **Step 3: 写实现**

`pc/usbscreen/session.py` 整个文件替换为：

```python
"""一次会话：一条控制连接 + 一条画面连接（每个世代重开一条）。

画面永远不排队：电脑按「未确认帧数」判断积压，积压就整条丢弃重来（重新对齐）；
iPad 进后台先说「暂停」，电脑立刻停画面、保持控制连接，等「恢复」再开。
"""
import json
import queue
import secrets
import select
import socket
import threading
import time

from . import control, protocol, video
from .backpressure import Backpressure, FpsPolicy
from .clock import now_us
from .measure import SecondStats

PAUSE, REALIGN, REFRESH = "pause", "realign", "refresh"  # 结束一个世代的三类原因


class Session:
    SNDBUF = 128 * 1024  # 画面连接的系统发送缓冲设小，积压留在本进程里看得见

    def __init__(self, ctl, open_conn, video_cmd, log, *, session_id, build="dev",
                 source_factory=video.VideoSource, size=(1600, 1200), tap=None, probe=None):
        self.ctl, self.open_conn, self.video_cmd, self.log = ctl, open_conn, video_cmd, log
        self.session_id, self.build, self.source_factory, self.size = session_id, build, source_factory, size
        self.tap = tap if tap is not None else video.StreamTap(None)
        self.probe = probe
        self.stats = ctl.stats
        self.bp, self.fps = Backpressure(), FpsPolicy()
        self.epoch = 0
        self.realigns = 0
        self.paused = False
        self._lock = threading.Lock()   # 保护 epoch、_cut、_src、_vsock、bp
        self._cut = None                # 当前世代被叫停的原因 (类别, 说明)；None 表示还在跑
        self._src = self._vsock = None
        self._blocked = False           # 发送线程正卡在写不进去的画面连接上
        self._resume = threading.Event()
        self._t_out = {}                # seq -> 从 ffmpeg 读完这帧的时刻，算「编码输出到提交显示」用
        self._mark = None               # (标签, 起点时刻)：等第一帧显示，量「恢复/连接到出画面」
        self._backlog = False
        ctl.handlers.update({protocol.PAUSE: self.on_pause, protocol.RESUME: self.on_resume,
                             protocol.KEYFRAME: self.on_keyframe, protocol.ACK: self.on_ack,
                             protocol.STATS: self.on_stats, protocol.MEASURE_RESULT: self.on_measure_result,
                             protocol.BYE: self.on_bye})
        ctl.on_second = self.on_second

    # ---- 起点计时：从「连接 / 恢复」到光标被确认、到第一帧显示 ----
    def mark(self, label):
        t0 = now_us()
        self._mark = (label, t0)
        self.ctl.resend_cursor()
        self.ctl.ping(on_pong=lambda: self.log(f"{label}：光标确认 {(now_us() - t0) / 1000:.0f} ms"))

    # ---- 控制连接上的消息（都在控制读线程里，不做耗时操作）----
    def on_pause(self, payload):
        (reason,) = protocol.unpack(protocol.PAUSE, payload)
        self.paused = self.ctl.paused = True
        self._resume.clear()
        self.log(f"iPad 暂停（原因 {reason}）：停画面，保持控制连接")
        self.cut(PAUSE, "iPad 暂停")

    def on_resume(self, payload):
        if not self.paused:
            return
        self.paused = self.ctl.paused = False
        self.ctl.skip_rtt_before_next_ping()
        self.log("iPad 恢复")
        self.mark("恢复")
        self._resume.set()

    def on_keyframe(self, payload):
        reason, code, epoch = protocol.unpack(protocol.KEYFRAME, payload)
        with self._lock:
            current, sent, acked = self.epoch, self.bp.sent, self.bp.acked
        if epoch != current:
            self.log(f"忽略过期的完整帧请求：世代 {epoch}，当前 {current}")
            return
        self.log(f"iPad 要完整帧：reason={reason} code={code} 世代={epoch} 已发到 seq={sent} 已确认到 seq={acked}")
        if reason == protocol.KF_DECODE_ERROR:
            path = self.tap.dump(f"e{epoch}-s{acked + 1}-c{code}")
            if path:
                self.log(f"出错前的码流已存到 {path}")
        self.cut(REALIGN, f"iPad 要完整帧（reason={reason} code={code}）", epoch)

    def on_ack(self, payload):
        epoch, seq, t_recv, t_decoded, t_present = protocol.unpack(protocol.ACK, payload)
        now = now_us()
        with self._lock:
            if epoch != self.epoch:
                return
            self.bp.on_ack(seq, now)
            self.stats.add("unacked", self.bp.unacked)
            if self.bp.unacked > Backpressure.UNACKED_LIMIT:
                self._backlog = True
        t_out, local = self._t_out.get(seq), self.ctl.clock.to_local(t_present)
        if t_present and t_out is not None and local is not None:
            self.stats.add("out2present_ms", round((local - t_out) / 1000, 2))
        mark = self._mark
        if t_present and mark is not None:
            self._mark = None
            self.log(f"{mark[0]}：首帧显示 {(now - mark[1]) / 1000:.0f} ms（世代 {epoch} seq {seq}）")

    def on_stats(self, payload):
        try:
            st = json.loads(payload)
        except ValueError:
            self.log(f"STATS 不是合法 JSON，已忽略：{payload[:80]!r}")
            return
        self.log(f"iPad {st}")
        if isinstance(st, dict):
            inflight, thermal = st.get("inflight_max", 0), st.get("thermal", 0)
            if isinstance(inflight, int) and isinstance(thermal, int) and self.fps.on_stats(inflight, thermal, time.monotonic()):
                self.cut(REFRESH, f"iPad 发热状态 {thermal}，帧率降到 {self.fps.fps}")

    def on_measure_result(self, payload):
        r = protocol.unpack_luma(payload)
        if r is not None and self.probe is not None and r[0] == self.epoch:
            self.probe.on_result(*r[1:], self.ctl.clock.offset_us)

    def on_bye(self, payload):
        reason, text = protocol.unpack_bye(payload)
        self.ctl.end(f"iPad 说再见：reason={reason} {text}")

    def on_second(self):
        """每秒一次（控制发送线程）：写「PC {...}」统计行，推进降帧率的滞回，测量做完就收尾。"""
        d = self.stats.take()
        if d:
            self.log("PC " + json.dumps(d))
        backlog, self._backlog = self._backlog, False
        if self.fps.on_second(backlog, time.monotonic()):
            self.cut(REFRESH, f"连续 5 分钟没有积压，帧率升回 {self.fps.fps}")
        if self.probe is not None and self.probe.done:
            self.ctl.end("测量完成")

    # ---- 画面：一个世代 = 一条画面连接 + 一个编码器进程 ----
    def cut(self, kind, text, epoch=None):
        """叫停当前世代（幂等）。epoch 给定时只在仍是那个世代时生效。在任何线程调用都不阻塞。"""
        with self._lock:
            if self._cut is not None or (epoch is not None and epoch != self.epoch):
                return
            self._cut = (kind, text)
            src, vsock = self._src, self._vsock
        if src is not None:
            src.close()
        if vsock is not None:
            _close(vsock)

    def video_loop(self):
        """在自己的线程里跑到会话结束。"""
        fails = 0
        while not self.ctl.stop.is_set():
            if self.paused:
                self._resume.wait(0.2)
                continue
            t0 = time.monotonic()
            cut, frames = self._run_epoch()
            if self.ctl.stop.is_set():
                break
            if cut is None:  # 没人叫停：画面源自己结束了，属异常
                fails = 0 if frames else fails + 1
                if fails == 5:
                    self.log("编码器连续 5 次启动失败，改为每 10 秒重试；请检查虚拟屏是否还在、显卡驱动是否正常")
                self.ctl.stop.wait(10 if fails >= 5 else max(0.0, 1.0 - (time.monotonic() - t0)))
                continue
            fails = 0
            kind, text = cut
            if kind == REALIGN:
                self.realigns += 1
                self.log(f"重新对齐（第 {self.realigns} 次）：{text}")
                if self.fps.on_realign(time.monotonic()):
                    self.log(f"60 秒内多次重新对齐且 iPad 解码跟不上，帧率降到 {self.fps.fps}")
            elif kind == REFRESH:
                self.log(f"重启编码器：{text}")

    def _run_epoch(self):
        """跑一个世代，返回 (叫停原因或 None, 发出的帧数)。"""
        with self._lock:
            self.epoch = self.epoch % 0xFFFF + 1
            epoch, self._cut, self._src, self._vsock = self.epoch, None, None, None
            self.bp.reset()
            self._t_out = {}
            fps = self.fps.fps
        if self.paused:
            return (PAUSE, "iPad 暂停"), 0
        t_start = time.monotonic()
        try:
            vsock = self.open_conn()
        except OSError as e:
            self.ctl.end(f"画面连接建不起来：{e!r}")
            return (PAUSE, ""), 0
        try:
            control.handshake(vsock, protocol.ROLE_VIDEO, self.session_id, self.build)
            vsock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, self.SNDBUF)
            vsock.setblocking(False)
        except OSError as e:
            _close(vsock)
            self.ctl.end(f"画面连接握手失败：{e!r}")
            return (PAUSE, ""), 0
        try:
            src = self.source_factory(self.video_cmd(fps))
        except Exception as e:
            _close(vsock)
            self.log(f"编码器起不来：{e!r}")
            return None, 0
        with self._lock:
            self._src, self._vsock = src, vsock
            cut = self._cut
        slot = queue.SimpleQueue()  # 待发槽：正常情况下发送线程立刻取走，里面是空的
        sender = threading.Thread(target=self._send_loop, args=(epoch, vsock, slot), daemon=True)
        seq = 0
        try:
            if cut is None:
                self.tap.start_epoch()
                sender.start()
                for au in src.frames():
                    t_out = now_us()
                    if self._cut is not None or self.ctl.stop.is_set():
                        break
                    sps, pps, slices, idr = video.split_frame(au)
                    if not slices:
                        continue
                    if seq == 0:
                        if not (idr and sps and pps):
                            continue  # 每个世代的第一帧必须是完整帧
                        slot.put((None, 0, protocol.pack_config(epoch, self.size[0], self.size[1], fps, 0, 0, sps, pps)))
                        self.log(f"世代 {epoch}：{fps} 帧，启动到首帧 {(time.monotonic() - t_start) * 1000:.0f} ms")
                    if self._blocked:
                        with self._lock:
                            self.bp.on_overflow()
                    self.tap.add(seq, t_out, au)
                    slot.put((seq, t_out, protocol.pack_frame(epoch, seq, protocol.FLAG_IDR if idr else 0, t_out, slices)))
                    seq += 1
        finally:
            with self._lock:
                cut = self._cut
                if cut is None:
                    self._cut = (PAUSE, "")  # 让发送线程退出
            src.close()
            _close(vsock)
            if sender.ident is not None:
                sender.join(1)
        if cut is None and not self.ctl.stop.is_set():
            for _ in range(20):  # 管道读到头后，进程返回码和错误输出可能稍晚才就绪
                if src.returncode is not None:
                    break
                time.sleep(0.05)
            self.log(f"画面源自行结束：returncode={src.returncode}\n{src.stderr_tail()}")
        return cut, seq

    def _send_loop(self, epoch, vsock, slot):
        """画面发送线程：从待发槽取一条发一条；非阻塞写，写不进去时帧留在本进程里。"""
        try:
            while self._alive(epoch):
                try:
                    seq, t_out, msg = slot.get(timeout=0.05)
                except queue.Empty:
                    continue
                t0 = time.perf_counter()
                view = memoryview(msg)
                while view:
                    try:
                        view = view[vsock.send(view):]
                    except BlockingIOError:
                        self._blocked = True
                        select.select([], [vsock], [], 0.05)
                        if not self._alive(epoch):
                            return
                self._blocked = False
                if seq is None:
                    continue
                now = now_us()
                with self._lock:
                    self.bp.on_sent(seq, now)
                    self._t_out[seq] = t_out
                    self._t_out.pop(seq - 600, None)
                self.stats.add("bytes", len(msg))
                self.stats.add("send_ms", round((time.perf_counter() - t0) * 1000, 2))
                if self.probe is not None:
                    self.probe.on_frame(seq, t_out, len(msg))
        except (OSError, ValueError) as e:
            self.cut(REALIGN, f"画面连接发送失败：{e!r}", epoch)
        finally:
            self._blocked = False

    def _alive(self, epoch):
        """发送线程每轮问一次：这个世代还在不在；顺便检查积压。"""
        with self._lock:
            if self._cut is not None or epoch != self.epoch or self.ctl.stop.is_set():
                return False
            reason = self.bp.check(now_us())
        if reason is not None:
            self.cut(REALIGN, reason, epoch)
            return False
        return True


def _close(sock):
    try:
        sock.close()
    except OSError:
        pass


def run_session(open_conn, video_cmd, rect, log, *, hook=None, source_factory=video.VideoSource,
                size=(1600, 1200), build="dev", tap=None, probe=None):
    """连上 iPad 跑一次会话，直到控制连接结束。

    open_conn()：返回一条连到 iPad 27100 端口的新连接（控制连接和每个世代的画面连接都用它开）。
    video_cmd(fps)：返回 ffmpeg 命令行。
    返回值："old-app"（iPad 上是没有握手的旧版 App）、"version"（协议版本不一致）、
    "done"（测量做完）、"ended"（其他原因结束，原因已写日志）。连不上时抛 ConnectionError / OSError。
    """
    session_id = secrets.token_hex(8)
    sock = open_conn()
    try:
        hello, reader, pending = control.handshake(sock, protocol.ROLE_CONTROL, session_id, build)
    except control.HelloTimeout:
        _close(sock)
        return "old-app"
    except control.VersionMismatch as e:
        _close(sock)
        log(f"{e}，请更新{'电脑端' if isinstance(e.remote, int) and e.remote > protocol.VERSION else ' iPad App'}")
        return "version"
    except BaseException:
        _close(sock)
        raise
    log(f"握手完成，会话 {session_id}，iPad：{hello}")
    ctl = control.ControlChannel(sock, reader, pending, log, {}, SecondStats())
    s = Session(ctl, open_conn, video_cmd, log, session_id=session_id, build=build,
                source_factory=source_factory, size=size, tap=tap, probe=probe)
    if hook is None:
        from . import cursor  # 延迟导入：cursor 在导入时要用 ctypes.windll，非 Windows 上会失败
        hook = cursor.run_hook

    def run_hook():
        try:
            # 第 4、5 个参数：事件到回调入口延迟（ms，丢掉 > 60000 的合成事件时间戳）、回调自身耗时（µs）
            hook(rect, ctl.on_move, ctl.stop,
                 lambda ms: ctl.stats.add("hook_ms", ms) if ms <= 60000 else None,
                 lambda us: ctl.stats.add("hook_cb_us", us))
        except Exception as e:
            log(f"鼠标钩子不可用，继续只推画面：{e!r}")

    threads = [threading.Thread(target=ctl.run_reader, daemon=True),
               threading.Thread(target=ctl.run_sender, daemon=True),
               threading.Thread(target=run_hook, daemon=True)]
    for t in threads:
        t.start()
    try:
        age = hello.get("active_ms")
        s.mark("连接" if not isinstance(age, int) else f"连接（iPad 回到前台已 {age} ms）")
        if probe is not None:
            ctl.send(protocol.pack_measure(protocol.MEASURE_LUMA))
        s.video_loop()
    except OSError as e:
        ctl.end(f"控制连接发送失败：{e!r}")
    finally:
        ctl.end("会话收尾")
        s.cut(PAUSE, "会话结束")
        s.tap.close()
        _close(sock)
        for t in threads:
            t.join(1)
    log(f"会话结束：{ctl.end_reason}")
    return "done" if probe is not None and probe.done else "ended"
```

- [ ] **Step 4: 删掉第 1 版的遗留**

`pc/usbscreen/protocol.py`：删掉文件末尾的 `cursor_payload` 函数（连同它上面的两个空行）。

`pc/tests/test_protocol.py`：删掉 `ProtocolTest` 里的这个方法（连同它上面的一个空行）：

```python
    def test_cursor_payload(self):
        self.assertEqual(p.cursor_payload(0.25, 0.5, True), struct.pack(">ffB", 0.25, 0.5, 1))
```

Run: `grep -rn --include="*.py" "cursor_payload\|run_once\|request_keyframe" pc/`
Expected: 只剩 `pc/usbscreen/__main__.py` 里的一处 `session.run_once(`（任务 8 重写 `__main__.py` 时去掉；在那之前 `python -m usbscreen run` 不能用，属预期）。

- [ ] **Step 5: 跑全部测试，确认通过**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -4`
Expected: `Ran 118 tests`，`OK (skipped=6)`。`test_session.py` 单独连跑 3 遍都要通过：`python3 -m unittest discover -s pc/tests -t pc -p "test_session.py" 2>&1 | tail -3`（19 个测试，约 10 秒一遍）。

Run（Windows）: `WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc" 2>&1 | tail -4`
Expected: `OK`。Windows 上套接字的行为和 Linux 不完全一样（非阻塞写、跨线程关闭），这一遍不能省。

- [ ] **Step 6: 提交**

```bash
git add pc/usbscreen/session.py pc/usbscreen/protocol.py pc/tests/test_session.py pc/tests/test_protocol.py
git commit -m "Session v2: video connection per epoch, ack-based backpressure, pause/resume" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 7: 带内延迟探测与日志汇总

**Files:**
- Create: `pc/usbscreen/probe.py`
- Create: `pc/tests/test_probe.py`
- Modify: `pc/usbscreen/measure.py`（整个文件替换）
- Modify: `pc/tests/test_measure.py`（整个文件替换）
- Modify: `pc/usbscreen/measure_ui.py`
- Modify: `pc/tests/test_session.py`

**Interfaces:**
- Consumes:
  - 里程碑 0：`measure.percentile`、`measure.SecondStats`、`measure.parse_log`、`measure.LABELS`、`measure_ui._borderless(win, (x, y, w, h))`。
  - 任务 6：`session.run_session(..., probe=...)` 对 `probe` 的调用约定（`.on_frame(seq, t_out_us, size)`、`.on_result(seq, luma, t_recv, t_decoded, t_present, offset_us)`、`.done`）；任务 6 的日志写法；测试文件里的 `Base`、`read`、`FakeIpad`。
- Produces:
  - `probe.LatencyProbe(want=200)`：`.on_flip(t0_us, white: bool)`、`.on_frame(seq, t_out_us, size)`、`.on_result(seq, luma, t_recv, t_decoded, t_present, offset_us) -> 样本 dict 或 None`、`.done`、`.samples`、`.report() -> str`。样本的键：`flip_to_out`、`out_to_recv`、`recv_to_decoded`、`decoded_to_present`、`total`（微秒）、`big_frame_agrees`（布尔）。
  - `measure_ui.run_flips(virt, on_flip, done, now_us) -> None`：在虚拟屏上全屏黑白翻转，必须在主线程调用。
  - `measure.summarize_log` 新增的键：`rtt_n rtt_ms_p50 rtt_ms_p99 rtt_ms_max out2present_ms_p50 out2present_ms_p95 out2present_ms_p99 unacked_max realigns keyframe_requests one_frame_tick_ratio ticks0 ticks2p gap_max stall_seconds inflight_max cursor_ms_p50_median cursor_ms_p95_median thermal_max events`；日志时间戳带不带毫秒都认。

配对规则（规格 4.1 甲）：iPad 报「第 seq 帧让画面中心亮度跨过了中点」。电脑按 seq 找到这帧从 ffmpeg 读完的时刻 `t_out`，再找 `t_out` 之前最近的、方向相同（变白 / 变黑）的那次翻转，得到四段。另用规格说的办法做交叉检查：翻转之后第一个「明显变大」的帧（字节数 ≥ 它前面 30 帧中位数的 3 倍）应该就是 iPad 报的那一帧，一致率写进报告。iPad 的三个时刻减去 `offset_us`（iPad 时钟 − 电脑时钟）换算到电脑时钟。

- [ ] **Step 1: 写失败的测试**

`pc/tests/test_probe.py`：

```python
import unittest

from usbscreen.probe import LatencyProbe

OFFSET = 5_000_000  # iPad 时钟比电脑时钟快 5 秒


def feed_frames(probe, flip_seq, n=40, big=60000, small=900):
    """第 i 帧在电脑时刻 i*16667 输出；第 flip_seq 帧是含翻转的大帧。"""
    for i in range(n):
        probe.on_frame(i, i * 16_667, big if i == flip_seq else small)


class LatencyProbeTest(unittest.TestCase):
    def test_segments_from_one_flip(self):
        pr = LatencyProbe(want=1)
        feed_frames(pr, flip_seq=31)
        t_out = 31 * 16_667
        pr.on_flip(t_out - 12_000, True)   # 翻转发生在这帧输出前 12 ms
        s = pr.on_result(31, 200, t_out + 2_000 + OFFSET, t_out + 16_000 + OFFSET, t_out + 30_000 + OFFSET, OFFSET)
        self.assertEqual(s, {"flip_to_out": 12_000, "out_to_recv": 2_000, "recv_to_decoded": 14_000,
                             "decoded_to_present": 14_000, "total": 42_000, "big_frame_agrees": True})
        self.assertTrue(pr.done)
        text = pr.report()
        self.assertIn("带内视频延迟：1 次翻转", text)
        self.assertIn("合计：翻转 → 提交显示: 中位 42.0 ms，95% 42.0 ms，99% 42.0 ms", text)
        self.assertIn("一致：1/1", text)

    def test_direction_must_match_and_each_flip_pairs_once(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        pr.on_flip(500_000, True)
        self.assertIsNone(pr.on_result(31, 10, OFFSET + 600_000, OFFSET + 610_000, OFFSET + 620_000, OFFSET))  # 变黑：方向不对
        self.assertIsNotNone(pr.on_result(31, 250, OFFSET + 600_000, OFFSET + 610_000, OFFSET + 620_000, OFFSET))
        self.assertIsNone(pr.on_result(32, 250, OFFSET + 600_000, OFFSET + 610_000, OFFSET + 620_000, OFFSET))  # 已配过
        self.assertEqual(len(pr.samples), 1)

    def test_unpairable_results_are_dropped(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        pr.on_flip(500_000, True)
        self.assertIsNone(pr.on_result(31, 250, 1, 2, 3, None))            # 还没对时
        self.assertIsNone(pr.on_result(31, 250, 1, 2, 0, OFFSET))          # 这帧没显示
        self.assertIsNone(pr.on_result(999, 250, 1, 2, 3, OFFSET))         # 不认识的帧
        self.assertIsNone(pr.on_result(10, 250, 1, 2, 3, OFFSET))          # 这帧在翻转之前就输出了
        self.assertEqual(pr.samples, [])
        self.assertFalse(pr.done)

    def test_big_frame_disagreement_is_reported(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        pr.on_flip(31 * 16_667 - 1000, True)
        s = pr.on_result(32, 250, OFFSET + 600_000, OFFSET + 610_000, OFFSET + 620_000, OFFSET)
        self.assertFalse(s["big_frame_agrees"])
        self.assertIn("一致：0/1", pr.report())

    def test_empty_report(self):
        self.assertIn("0 次翻转", LatencyProbe().report())


if __name__ == "__main__":
    unittest.main()
```

`pc/tests/test_measure.py` 整个文件替换为（前半部分是里程碑 0 的原样，后面多了 `M1_LOG` 和 `SummarizeM1Test`，`test_format_has_one_line_per_item` 的行数多了一行「事件：」）：

```python
import unittest

from usbscreen import measure

LOG = """\
10:00:00 已连上 iPad，开始推流
10:00:01 iPad {'decode_fps': 60, 'decode_errors': 0, 'decode_ms_avg': 13.2, 'decode_ms_max': 19.5, 'dropped': 0, 'last_error': 0}
10:00:01 PC {"bytes": [100, 300, 200], "send_ms": [0.5, 1.5, 1.0], "hook_ms": [0, 1]}
10:00:02 iPad {'decode_fps': 41, 'decode_errors': 3, 'decode_ms_avg': 14.0, 'decode_ms_max': 35.0, 'dropped': 2, 'last_error': -12909}
10:00:02 PC {"bytes": [5000], "send_ms": [4.0], "hook_ms": [16]}
10:00:03 iPad {broken}
10:00:03 PC {not json}
"""


class PercentileTest(unittest.TestCase):
    def test_nearest_rank(self):
        v = list(range(1, 101))
        self.assertEqual(measure.percentile(v, 50), 50)
        self.assertEqual(measure.percentile(v, 99), 99)
        self.assertEqual(measure.percentile(v, 100), 100)
        self.assertEqual(measure.percentile([7], 99), 7)
        self.assertEqual(measure.percentile([3, 1, 2], 50), 2)

    def test_empty_is_none(self):
        self.assertIsNone(measure.percentile([], 50))


class SecondStatsTest(unittest.TestCase):
    def test_add_take_clears(self):
        s = measure.SecondStats()
        s.add("bytes", 10)
        s.add("bytes", 20)
        s.add("hook_ms", 1)
        self.assertEqual(s.take(), {"bytes": [10, 20], "hook_ms": [1]})
        self.assertEqual(s.take(), {})


class SummarizeTest(unittest.TestCase):
    def test_summary_counts_and_percentiles(self):
        s = measure.summarize_log(LOG.splitlines())
        self.assertEqual(s["lines_read"], 7)
        self.assertEqual(s["lines_bad"], 2)
        self.assertEqual(s["ipad_seconds"], 2)
        self.assertEqual(s["fps_median"], 50.5)
        self.assertEqual(s["fps_min"], 41)
        self.assertEqual(s["fps_below_58"], 1)
        self.assertEqual(s["decode_errors"], 3)
        self.assertEqual(s["error_seconds"], 1)
        self.assertEqual(s["decode_ms_max"], 35.0)
        self.assertEqual((s["slow20_seconds"], s["slow33_seconds"]), (1, 1))
        self.assertEqual(s["frames"], 4)
        self.assertEqual((s["bytes_p50"], s["bytes_p95"], s["bytes_max"]), (200, 5000, 5000))
        self.assertEqual((s["send_ms_p50"], s["send_ms_max"]), (1.0, 4.0))
        self.assertEqual((s["hook_n"], s["hook_ms_max"]), (3, 16))

    def test_empty_log(self):
        s = measure.summarize_log([])
        self.assertEqual(s["ipad_seconds"], 0)
        self.assertIsNone(s["fps_median"])
        self.assertIsNone(s["bytes_p50"])

    def test_format_has_one_line_per_item(self):
        text = measure.format_summary(measure.summarize_log(LOG.splitlines()))
        self.assertIn("解码错误合计: 3", text)
        self.assertIn("每帧字节 最大: 5000", text)
        self.assertEqual(len(text.splitlines()), len(measure.LABELS) + 1)


M1_LOG = """\
10:00:00.120 握手完成，会话 00112233aabbccdd，iPad：{'protocol': 2}
10:00:00.180 连接：光标确认 3 ms
10:00:00.530 连接：首帧显示 410 ms（世代 1 seq 0）
10:00:01.000 iPad {'decode_fps': 60, 'decode_errors': 0, 'decode_ms_avg': 13.2, 'decode_ms_max': 19.5, 'ticks0': 1, 'ticks1': 58, 'ticks2p': 1, 'gap_max': 1, 'inflight_max': 2, 'cursor_ms_p50': 9.5, 'cursor_ms_p95': 15.0, 'thermal': 0}
10:00:01.001 PC {"bytes": [100], "send_ms": [0.5], "rtt_ms": [1.1, 0.9], "out2present_ms": [20.0, 30.0], "unacked": [1, 2]}
10:00:02.000 iPad {'decode_fps': 60, 'decode_errors': 0, 'decode_ms_avg': 13.2, 'decode_ms_max': 19.5, 'ticks0': 4, 'ticks1': 56, 'ticks2p': 0, 'gap_max': 4, 'inflight_max': 3, 'cursor_ms_p50': 10.5, 'cursor_ms_p95': 17.0, 'thermal': 1}
10:00:02.001 PC {"rtt_ms": [4.0], "unacked": [7]}
10:00:02.500 iPad 要完整帧：reason=1 code=-12909 世代=1 已发到 seq=130 已确认到 seq=128
10:00:02.501 重新对齐（第 1 次）：iPad 要完整帧（reason=1 code=-12909）
10:00:09.000 会话结束：iPad 关闭了控制连接
"""


class SummarizeM1Test(unittest.TestCase):
    def test_millisecond_timestamps_and_m1_fields(self):
        s = measure.summarize_log(M1_LOG.splitlines())
        self.assertEqual(s["ipad_seconds"], 2)
        self.assertEqual((s["rtt_n"], s["rtt_ms_p50"], s["rtt_ms_p99"], s["rtt_ms_max"]), (3, 1.1, 4.0, 4.0))
        self.assertEqual((s["out2present_ms_p50"], s["out2present_ms_p95"]), (20.0, 30.0))
        self.assertEqual(s["unacked_max"], 7)
        self.assertEqual((s["realigns"], s["keyframe_requests"]), (1, 1))
        self.assertEqual(s["one_frame_tick_ratio"], round(114 / 120, 4))
        self.assertEqual((s["ticks0"], s["ticks2p"], s["gap_max"], s["stall_seconds"]), (5, 1, 4, 1))
        self.assertEqual((s["inflight_max"], s["thermal_max"]), (3, 1))
        self.assertEqual((s["cursor_ms_p50_median"], s["cursor_ms_p95_median"]), (10.0, 16.0))
        self.assertEqual(len(s["events"]), 5)

    def test_events_are_listed_in_the_text(self):
        text = measure.format_summary(measure.summarize_log(M1_LOG.splitlines()))
        self.assertIn("重新对齐次数: 1", text)
        self.assertIn("  10:00:00.530 连接：首帧显示 410 ms（世代 1 seq 0）", text)
        self.assertIn("  10:00:09.000 会话结束：iPad 关闭了控制连接", text)

    def test_old_log_without_m1_fields_gives_none(self):
        s = measure.summarize_log(LOG.splitlines())
        self.assertIsNone(s["rtt_ms_p99"])
        self.assertIsNone(s["one_frame_tick_ratio"])
        self.assertEqual(s["realigns"], 0)


if __name__ == "__main__":
    unittest.main()
```

`pc/tests/test_session.py`：导入处在 `from usbscreen import session, video` 下面加一行

```python
from usbscreen.probe import LatencyProbe
```

并在文件末尾 `if __name__ == "__main__":` 的上方插入（前后各空两行）：

```python
class ProbeTest(Base):
    def test_measure_command_sent_results_reach_probe_and_session_returns_done(self):
        pr = LatencyProbe(want=1)
        self.start(probe=pr)
        ctl, creader = self.ipad.wait("control", 1)
        v, vr = self.ipad.wait("video", 1)
        got = read(ctl, creader, 2, only=(p.MEASURE, p.PING))
        self.assertIn((p.MEASURE, bytes([p.MEASURE_LUMA])), got)
        seq, t = p.unpack(p.PING, next(m[1] for m in got if m[0] == p.PING))
        ctl.sendall(p.pack(p.PONG, seq, t, t))                      # 对时：两边时钟当作一样
        frames = [p.unpack_frame(m[1]) for m in read(v, vr, 4, only=(p.VIDEO,))]
        epoch, fseq, _, t_out = frames[-1][:4]
        time.sleep(0.2)
        pr.on_flip(t_out - 10_000, True)
        ctl.sendall(p.pack_luma(epoch, fseq, 230, t_out + 2_000, t_out + 15_000, t_out + 30_000))
        self.t.join(4)
        self.assertEqual(self.result, ["done"])
        self.assertEqual(len(pr.samples), 1)
        self.assertEqual(pr.samples[0]["flip_to_out"], 10_000)
        self.assertIn("会话结束：测量完成", self.log_text())
```

- [ ] **Step 2: 跑测试，确认失败**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc -p "test_[pms]*.py" 2>&1 | tail -6`
Expected: `test_probe.py`、`test_session.py` ERROR（`ImportError: cannot import name 'probe'` / `No module named 'usbscreen.probe'`）；`test_measure.py` 的 `SummarizeM1Test` FAIL 或 KeyError。

- [ ] **Step 3: 写实现**

`pc/usbscreen/probe.py`：

```python
"""带内视频延迟探测的纯计算：把「翻转时刻」「电脑发出的帧」「iPad 的亮度回报」配成一条条延迟样本。"""
import collections
import statistics
import threading

from .measure import percentile

SEGMENTS = [("flip_to_out", "翻转 → 编码输出"), ("out_to_recv", "编码输出 → iPad 收完"),
            ("recv_to_decoded", "收完 → 解码完"), ("decoded_to_present", "解码完 → 提交显示"),
            ("total", "合计：翻转 → 提交显示")]


class LatencyProbe:
    """时刻单位都是微秒。on_flip / on_frame / on_result 分别在窗口线程、画面发送线程、控制读线程里调用。"""

    def __init__(self, want=200):
        self.want = want
        self.samples = []
        self._lock = threading.Lock()
        self._flips = collections.deque(maxlen=8)     # [翻转调用返回的时刻（电脑时钟）, 翻成白色?]
        self._frames = collections.deque(maxlen=600)  # (seq, t_out, 字节数)

    @property
    def done(self):
        return len(self.samples) >= self.want

    def on_flip(self, t0, white):
        with self._lock:
            self._flips.append((t0, white))

    def on_frame(self, seq, t_out, size):
        with self._lock:
            self._frames.append((seq, t_out, size))

    def on_result(self, seq, luma, t_recv, t_decoded, t_present, offset_us):
        """iPad 报告：第 seq 帧让画面中心亮度跨过了中点。三个时刻是 iPad 时钟；offset_us = iPad 时钟 − 电脑时钟。

        配上了返回样本字典并记入 samples；配不上（没有对时、找不到那一帧或对应的翻转、帧没显示）返回 None。
        """
        if offset_us is None or not t_present:
            return None
        white = luma >= 128
        with self._lock:
            frames = list(self._frames)
            t_out = next((t for s, t, _ in frames if s == seq), None)
            if t_out is None:
                return None
            flip = next((f for f in reversed(self._flips) if f[0] <= t_out and f[1] == white), None)
            if flip is None:
                return None
            while self._flips and self._flips[0][0] <= flip[0]:
                self._flips.popleft()  # 这次翻转和更早的都不再配
            recv, decoded, present = t_recv - offset_us, t_decoded - offset_us, t_present - offset_us
            sample = {"flip_to_out": t_out - flip[0], "out_to_recv": recv - t_out, "recv_to_decoded": decoded - recv,
                      "decoded_to_present": present - decoded, "total": present - flip[0],
                      "big_frame_agrees": _first_big_frame(frames, flip[0]) == seq}
            self.samples.append(sample)
            return sample

    def report(self):
        """每段的中位、95%、99%（毫秒）。"""
        n = len(self.samples)
        lines = [f"带内视频延迟：{n} 次翻转"]
        for key, label in SEGMENTS:
            v = [s[key] / 1000 for s in self.samples]
            if v:
                lines.append(f"{label}: 中位 {percentile(v, 50):.1f} ms，95% {percentile(v, 95):.1f} ms，"
                             f"99% {percentile(v, 99):.1f} ms")
        agree = sum(1 for s in self.samples if s["big_frame_agrees"])
        lines.append(f"翻转后第一个大帧与 iPad 报的帧一致：{agree}/{n}")
        return "\n".join(lines)


def _first_big_frame(frames, t0):
    """t0 之后第一个「明显比前面大」的帧的序号：字节数 ≥ 它前面 30 帧中位数的 3 倍。找不到返回 None。"""
    for i, (seq, t_out, size) in enumerate(frames):
        if t_out <= t0:
            continue
        prev = [s for _, _, s in frames[max(0, i - 30):i]]
        if prev and size >= 3 * statistics.median(prev):
            return seq
    return None
```

`pc/usbscreen/measure.py` 整个文件替换为：

```python
"""测量里的纯计算：分位数、每秒统计、日志汇总。只用标准库，WSL 和 Windows 都能跑。"""
import ast
import json
import math
import re
import statistics


def percentile(values, p):
    """最近秩法分位数，p 取 0~100；空列表返回 None。"""
    if not values:
        return None
    s = sorted(values)
    return s[max(1, math.ceil(p / 100 * len(s))) - 1]


class SecondStats:
    """按名字攒数值，每秒取走一次。

    add 可能在鼠标钩子线程里调用，所以不加锁：只做一次字典查找和一次 list.append。
    take 与 add 撞上时，那一个值可能记到上一秒，可以接受。
    """

    def __init__(self):
        self._d = {}

    def add(self, key, value):
        self._d.setdefault(key, []).append(value)

    def take(self):
        d, self._d = self._d, {}
        return d


_LINE = re.compile(r"^\d\d:\d\d:\d\d(?:\.\d{3})? (iPad|PC) (\{.*\})\s*$")
_EVENT = re.compile(r"(重新对齐（第 \d+ 次）|(?:恢复|连接)[^：]*：(?:光标确认|首帧显示) \d+ ms|iPad 要完整帧：|会话结束：)")


def parse_log(lines):
    """读 usbscreen 的日志行，返回 (iPad 每秒统计的字典列表, 电脑端各项数值的合并列表, 读到的行数, 坏行数)。

    认两种行：`HH:MM:SS iPad {...}`（Python 字典写法）和 `HH:MM:SS PC {...}`（JSON，值是列表）。
    """
    ipad, pc = [], {}
    read = bad = 0
    for line in lines:
        read += 1
        m = _LINE.match(line)
        if not m:
            if _EVENT.search(line):
                pc.setdefault("events", []).append(line.strip())
            continue
        try:
            d = ast.literal_eval(m.group(2)) if m.group(1) == "iPad" else json.loads(m.group(2))
        except (ValueError, SyntaxError):
            bad += 1
            continue
        if not isinstance(d, dict):
            bad += 1
        elif m.group(1) == "iPad":
            ipad.append(d)
        else:
            for k, v in d.items():
                if isinstance(v, list):
                    pc.setdefault(k, []).extend(v)
    return ipad, pc, read, bad


def summarize_log(lines):
    ipad, pc, read, bad = parse_log(lines)

    def col(key):
        return [d[key] for d in ipad if isinstance(d.get(key), (int, float))]

    fps, errs, avg, mx = col("decode_fps"), col("decode_errors"), col("decode_ms_avg"), col("decode_ms_max")
    size, send, hook = pc.get("bytes", []), pc.get("send_ms", []), [v for v in pc.get("hook_ms", []) if v <= HOOK_MS_MAX_VALID]
    cb = pc.get("hook_cb_us", [])
    rtt, o2p, unacked, events = pc.get("rtt_ms", []), pc.get("out2present_ms", []), pc.get("unacked", []), pc.get("events", [])
    t0, t1, t2, gap = col("ticks0"), col("ticks1"), col("ticks2p"), col("gap_max")
    ticks = sum(t0) + sum(t1) + sum(t2)
    cur50, cur95 = col("cursor_ms_p50"), col("cursor_ms_p95")
    return {
        "rtt_n": len(rtt), "rtt_ms_p50": percentile(rtt, 50), "rtt_ms_p99": percentile(rtt, 99),
        "rtt_ms_max": max(rtt) if rtt else None,
        "out2present_ms_p50": percentile(o2p, 50), "out2present_ms_p95": percentile(o2p, 95),
        "out2present_ms_p99": percentile(o2p, 99),
        "unacked_max": max(unacked) if unacked else None,
        "realigns": sum(1 for e in events if "重新对齐（第" in e),
        "keyframe_requests": sum(1 for e in events if "iPad 要完整帧：" in e),
        "one_frame_tick_ratio": round(sum(t1) / ticks, 4) if ticks else None,
        "ticks0": sum(t0), "ticks2p": sum(t2),
        "gap_max": max(gap) if gap else None, "stall_seconds": sum(1 for v in gap if v >= 3),
        "inflight_max": max(col("inflight_max"), default=None),
        "cursor_ms_p50_median": statistics.median(cur50) if cur50 else None,
        "cursor_ms_p95_median": statistics.median(cur95) if cur95 else None,
        "thermal_max": max(col("thermal"), default=None),
        "events": events,
        "lines_read": read, "lines_bad": bad, "ipad_seconds": len(ipad),
        "fps_median": statistics.median(fps) if fps else None,
        "fps_min": min(fps) if fps else None,
        "fps_below_58": sum(1 for v in fps if v < 58),
        "decode_errors": sum(errs), "error_seconds": sum(1 for v in errs if v > 0),
        "decode_ms_avg_median": statistics.median(avg) if avg else None,
        "decode_ms_max": max(mx) if mx else None,
        "slow20_seconds": sum(1 for v in mx if v > 20), "slow33_seconds": sum(1 for v in mx if v > 33),
        "frames": len(size),
        "bytes_p50": percentile(size, 50), "bytes_p95": percentile(size, 95), "bytes_max": max(size) if size else None,
        "send_ms_p50": percentile(send, 50), "send_ms_p99": percentile(send, 99),
        "send_ms_max": max(send) if send else None,
        "hook_n": len(hook), "hook_ms_max": max(hook) if hook else None,
        "hook_ms_mean": sum(hook) / len(hook) if hook else None,
        "hook_ms_nonzero_share": sum(1 for v in hook if v > 0) / len(hook) if hook else None,
        "hook_cb_n": len(cb), "hook_cb_us_p50": percentile(cb, 50), "hook_cb_us_p99": percentile(cb, 99),
        "hook_cb_us_max": max(cb) if cb else None,
    }


LABELS = [
    ("lines_read", "读到的日志行数"), ("lines_bad", "格式不对被跳过的统计行"), ("ipad_seconds", "iPad 统计的秒数"),
    ("fps_median", "解码帧率中位"), ("fps_min", "解码帧率最低"), ("fps_below_58", "帧率低于 58 的秒数"),
    ("decode_errors", "解码错误合计"), ("error_seconds", "有解码错误的秒数"),
    ("decode_ms_avg_median", "每帧解码耗时中位 ms"), ("decode_ms_max", "最长单帧解码 ms"),
    ("slow20_seconds", "含 >20 ms 慢帧的秒数"), ("slow33_seconds", "含 >33 ms 慢帧的秒数"),
    ("frames", "电脑发出的帧数"), ("bytes_p50", "每帧字节 中位"), ("bytes_p95", "每帧字节 95%"),
    ("bytes_max", "每帧字节 最大"), ("send_ms_p50", "发送耗时 ms 中位"), ("send_ms_p99", "发送耗时 ms 99%"),
    ("send_ms_max", "发送耗时 ms 最大"), ("hook_n", "钩子回调次数"),
    ("hook_ms_max", "事件到回调入口延迟 ms 最大（分辨率约 15.6 ms）"),
    ("hook_ms_mean", "事件到回调入口延迟 ms 平均（分辨率约 15.6 ms）"),
    ("hook_ms_nonzero_share", "事件到回调入口延迟非零占比"),
    ("hook_cb_n", "钩子回调自身耗时样本数"), ("hook_cb_us_p50", "钩子回调自身耗时 µs 中位"),
    ("hook_cb_us_p99", "钩子回调自身耗时 µs 99%"), ("hook_cb_us_max", "钩子回调自身耗时 µs 最大"),
    ("rtt_n", "心跳往返样本数"), ("rtt_ms_p50", "心跳往返 ms 中位"), ("rtt_ms_p99", "心跳往返 ms 99%"),
    ("rtt_ms_max", "心跳往返 ms 最大"),
    ("out2present_ms_p50", "编码输出→提交显示 ms 中位"), ("out2present_ms_p95", "编码输出→提交显示 ms 95%"),
    ("out2present_ms_p99", "编码输出→提交显示 ms 99%"), ("unacked_max", "未确认帧数 最大"),
    ("realigns", "重新对齐次数"), ("keyframe_requests", "iPad 要完整帧次数"),
    ("one_frame_tick_ratio", "恰好一帧新画面的刷新周期占比"), ("ticks0", "没有新帧的刷新周期数"),
    ("ticks2p", "有两帧以上新帧的刷新周期数"), ("gap_max", "连续没有新帧的最长周期数"),
    ("stall_seconds", "出现 ≥3 个周期没有新帧的秒数"), ("inflight_max", "在解码中的帧数 最大"),
    ("cursor_ms_p50_median", "光标带内延迟 ms 中位（各秒中位的中位）"),
    ("cursor_ms_p95_median", "光标带内延迟 ms 95%（各秒 95% 的中位）"), ("thermal_max", "发热状态 最大"),
]


def format_summary(s):
    lines = [f"{label}: {s.get(key)}" for key, label in LABELS]
    return "\n".join(lines + ["事件："] + [f"  {e}" for e in s.get("events", [])])
```

`pc/usbscreen/measure_ui.py`，三处改动：

（a）第一行的文档字符串换成：

```python
"""测量用的窗口：计时窗口（相机实拍用）、清晰度测试图、黑白翻转窗口。纯计算在模块顶层，tkinter 只在 run_* 里导入。"""
```

（b）导入里在 `import os` 下面加一行 `import random`。

（c）文件末尾追加（前面空两行）：

```python
def run_flips(virt, on_flip, done, now_us):
    """在虚拟屏上全屏黑白翻转，间隔随机 300~700 ms；每次翻转画完后调用 on_flip(时刻, 是否翻成白)。

    done() 返回真时关窗返回；按 Esc 也返回。必须在主线程里调用。
    """
    import tkinter as tk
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
```

- [ ] **Step 4: 跑全部测试，确认通过**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -4`
Expected: `Ran 127 tests`，`OK (skipped=6)`。

Run（Windows）: `WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc" 2>&1 | tail -4`
Expected: `OK`。

实施者不要运行 `run_flips`（会在使用者的副屏上全屏闪黑白）。

- [ ] **Step 5: 提交**

```bash
git add pc/usbscreen/probe.py pc/usbscreen/measure.py pc/usbscreen/measure_ui.py pc/tests/test_probe.py pc/tests/test_measure.py pc/tests/test_session.py
git commit -m "In-band latency probe and v2 log summary" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 8: 主循环——设备事件、快速重连、旧版 App 提示、`measure latency` 子命令

**Files:**
- Modify: `pc/usbscreen/__main__.py`（整个文件替换）
- Create: `pc/tests/test_main_supervise.py`

**Interfaces:**
- Consumes:
  - 任务 6：`session.run_session(open_conn, video_cmd, rect, log, *, size, build, tap, probe) -> "old-app" | "version" | "done" | "ended"`，连不上时抛 `ConnectionError` / `OSError`。
  - 任务 3：`usbmux.DeviceWatcher()`（`.start()`、`.device()`、`.changed`）、`usbmux.connect(device_id, port)`。
  - 任务 2：`backpressure.retry_delay(elapsed_s)`、`backpressure.Throttle(60).ok(now_s)`。
  - 任务 4：`video.StreamTap(directory, record=bool)`、`video.ffmpeg_cmd(ffmpeg, output_idx, fps=...)`；现有 `video.find_output(ffmpeg, width, height)`（找不到抛 `RuntimeError`）。
  - 任务 7：`probe.LatencyProbe(want)`（`.on_flip`、`.done`、`.report()`）、`measure_ui.run_flips(virt, on_flip, done, now_us)`；任务 2 的 `clock.now_us`。
  - 里程碑 0：`measure.summarize_log` / `format_summary`、`measure_ui.run_timer` / `run_chart`、`cursor.monitor_rect(w, h)`、`cursor.primary_size()`。
- Produces:
  - `__main__.supervise(a, rect, probe=None, stop=None)`：`a` 需要有属性 `ffmpeg`、`dump_dir`、`record`。
  - `__main__.log(msg)`：时间戳带毫秒 `HH:MM:SS.mmm`。
  - 命令行：`run`、`probe`、`summarize <日志>`、`measure timer|chart|latency`；选项 `--ffmpeg`、`--scale`、`--flips`（默认 200）、`--dump-dir`（默认 `decode-dumps`）、`--record`。
  - 日志写法：`等待 iPad 接入（USB）`、`iPad 已接入（USB，设备号 N）`、`连不上 iPad（持续重试）：…`、`iPad 上的 App 版本过旧，需要重新安装`（每分钟最多一次）。
  - 电脑端握手里的 `build` 取环境变量 `USBSCREEN_BUILD`，没设就是 `dev`。

行为（规格 5.4、5.5）：没有设备时等设备事件，不轮询列表；有设备就连；会话结束后立刻按 `retry_delay` 的间隔重连（刚断开时 100 ms 一次）；iPad 上是旧版 App（握手等不到）或协议版本不一致时，每 1 秒重试一次、不建画面连接；找不到虚拟屏时每 10 秒重试。

- [ ] **Step 1: 写失败的测试**

`pc/tests/test_main_supervise.py`：

```python
import argparse
import threading
import time
import unittest
from unittest import mock

from usbscreen import __main__ as m
from usbscreen import session, usbmux, video


class FakeWatcher:
    dev = 4

    def __init__(self):
        self.changed = threading.Event()
        FakeWatcher.last = self

    def start(self):
        pass

    def device(self):
        return FakeWatcher.dev


class SuperviseTest(unittest.TestCase):
    def setUp(self):
        FakeWatcher.dev = 4
        self.calls, self.logs, self.stop = [], [], threading.Event()
        self.script = []
        self.a = argparse.Namespace(ffmpeg="ffmpeg.exe", dump_dir=None, record=False)

    def fake_run(self, open_conn, video_cmd, rect, log, **kw):
        self.calls.append((time.monotonic(), kw, video_cmd(30)))
        if len(self.calls) > len(self.script):
            self.stop.set()
            return "ended"
        r = self.script[len(self.calls) - 1]
        if isinstance(r, Exception):
            raise r
        return r

    def go(self, probe=None):
        with mock.patch.object(session, "run_session", self.fake_run), \
                mock.patch.object(usbmux, "DeviceWatcher", FakeWatcher), \
                mock.patch.object(video, "find_output", return_value=1), \
                mock.patch.object(m, "log", self.logs.append):
            t = threading.Thread(target=m.supervise, args=(self.a, (1920, 0, 3520, 1200), probe, self.stop))
            t.start()
            t.join(8)
            self.assertFalse(t.is_alive())

    def gaps(self):
        times = [c[0] for c in self.calls]
        return [b - a for a, b in zip(times, times[1:])]

    def test_session_gets_size_build_tap_and_fps_aware_command(self):
        self.go()
        _, kw, cmd = self.calls[0]
        self.assertEqual(kw["size"], (1600, 1200))
        self.assertEqual(kw["build"], "dev")
        self.assertIsInstance(kw["tap"], video.StreamTap)
        self.assertIn("ddagrab=output_idx=1:framerate=30:draw_mouse=0,hwdownload,format=bgra,format=nv12", cmd)

    def test_old_app_logged_once_per_minute_and_retried_every_second(self):
        self.script = ["old-app", "old-app"]
        self.go()
        self.assertEqual(sum("iPad 上的 App 版本过旧，需要重新安装" in l for l in self.logs), 1)
        self.assertTrue(all(0.9 <= g <= 1.6 for g in self.gaps()), self.gaps())

    def test_ended_session_and_connect_errors_retry_fast(self):
        self.script = ["ended", ConnectionError("usbmux Connect 返回 3"), ConnectionError("usbmux Connect 返回 3")]
        self.go()
        self.assertEqual(len(self.calls), 4)
        self.assertTrue(all(g < 0.5 for g in self.gaps()), self.gaps())
        self.assertEqual(sum("连不上 iPad" in l for l in self.logs), 1)   # 状态不变不重复记

    def test_waits_for_device_then_connects_as_soon_as_it_appears(self):
        FakeWatcher.dev = None

        def plug():
            time.sleep(0.4)
            FakeWatcher.dev = 9
            FakeWatcher.last.changed.set()

        threading.Thread(target=plug, daemon=True).start()
        t0 = time.monotonic()
        self.go()
        self.assertEqual(sum("等待 iPad 接入（USB）" in l for l in self.logs), 1)
        self.assertTrue(any("iPad 已接入（USB，设备号 9）" in l for l in self.logs))
        self.assertLess(self.calls[0][0] - t0, 1.0)

    def test_returns_when_measurement_is_done(self):
        self.script = ["done", "ended"]
        self.go(probe=object())
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
```

- [ ] **Step 2: 跑测试，确认失败**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc -p "test_main_supervise.py" -v 2>&1 | tail -6`
Expected: 5 个测试都 ERROR，`AttributeError: module 'usbscreen.__main__' has no attribute 'supervise'`。

- [ ] **Step 3: 写实现**

`pc/usbscreen/__main__.py` 整个文件替换为：

```python
import argparse
import os
import sys
import threading
import time

WIDTH, HEIGHT, PORT = 1600, 1200, 27100


def log(msg):
    t = time.time()
    print(time.strftime("%H:%M:%S", time.localtime(t)) + ".%03d" % (t % 1 * 1000), msg, flush=True)


def reconfigure_output():
    # 重定向到文件时中文 Windows 默认写 GBK；统一成 UTF-8，日志才能被 utf-8 读回
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def supervise(a, rect, probe=None, stop=None):
    """一直跑：等设备 → 连 → 跑会话 → 断了按快速重连的间隔再连。probe 做完或 stop 置位后返回。"""
    from . import session, usbmux, video
    from .backpressure import Throttle, retry_delay
    stop = stop or threading.Event()
    state = None  # 只在状态变化时记日志

    def note(new, msg):
        nonlocal state
        if state != new:
            state = new
            log(msg)

    out = None
    while out is None and not stop.is_set():
        try:
            out = video.find_output(a.ffmpeg, WIDTH, HEIGHT)
        except RuntimeError as e:
            note("no-screen", f"{e}，每 10 秒重试")
            stop.wait(10)
    log(f"虚拟屏 ddagrab output_idx={out}，桌面矩形 {rect}")
    tap = video.StreamTap(a.dump_dir, record=a.record)
    watcher = usbmux.DeviceWatcher()
    watcher.start()
    old_app, lost_at, last_dev = Throttle(60), time.monotonic(), None
    build = os.environ.get("USBSCREEN_BUILD", "dev")
    while not stop.is_set():
        dev = watcher.device()
        if dev is None:
            last_dev = None
            note("wait", "等待 iPad 接入（USB）")
            watcher.changed.wait(1)
            watcher.changed.clear()
            lost_at = time.monotonic()
            continue
        if dev != last_dev:
            last_dev = dev
            log(f"iPad 已接入（USB，设备号 {dev}）")
        try:
            result = session.run_session(lambda: usbmux.connect(dev, PORT),
                                         lambda fps: video.ffmpeg_cmd(a.ffmpeg, out, fps=fps),
                                         rect, log, size=(WIDTH, HEIGHT), build=build, tap=tap, probe=probe)
        except (ConnectionError, OSError) as e:
            note("conn-err", f"连不上 iPad（持续重试）：{e}")
            stop.wait(retry_delay(time.monotonic() - lost_at))
            continue
        except Exception as e:
            log(f"会话异常：{e!r}")
            result = "ended"
        if result == "done":
            return
        if result in ("old-app", "version"):
            if result == "old-app" and old_app.ok(time.monotonic()):
                log("iPad 上的 App 版本过旧，需要重新安装")
            stop.wait(1.0)
            continue
        state, lost_at = None, time.monotonic()
        stop.wait(retry_delay(0))


def main(argv=None):
    reconfigure_output()
    ap = argparse.ArgumentParser(prog="usbscreen")
    ap.add_argument("command", choices=["run", "probe", "measure", "summarize"])
    ap.add_argument("arg", nargs="?", help="measure 后跟 timer、chart 或 latency；summarize 后跟日志文件路径")
    ap.add_argument("--ffmpeg", default=r"bin\ffmpeg.exe")
    ap.add_argument("--scale", type=int, default=150, help="measure chart：虚拟屏的 Windows 缩放百分比")
    ap.add_argument("--flips", type=int, default=200, help="measure latency：要配成多少次翻转")
    ap.add_argument("--dump-dir", default="decode-dumps", help="iPad 报解码错误时，出错前 2 秒的码流存到这里")
    ap.add_argument("--record", action="store_true", help="另把每个世代的完整码流写到 --dump-dir（排查解码错误时用）")
    a = ap.parse_args(argv)
    if a.command == "summarize":
        if not a.arg:
            ap.error("summarize 后面要跟日志文件路径")
        from . import measure  # 汇总只用纯计算，WSL 上也能跑
        with open(a.arg, encoding="utf-8", errors="replace") as f:
            print(measure.format_summary(measure.summarize_log(f)))
        return
    from . import cursor  # 以下都要 Windows：延迟导入，别的平台跑测试时不报错
    rect = cursor.monitor_rect(WIDTH, HEIGHT)
    if a.command == "measure":
        if a.arg not in ("timer", "chart", "latency"):
            ap.error("measure 后面要跟 timer、chart 或 latency")
        from . import measure_ui
        if a.arg == "timer":
            measure_ui.run_timer(rect, cursor.primary_size())
        elif a.arg == "chart":
            measure_ui.run_chart(rect, a.scale)
        else:
            from . import clock, probe as probe_mod
            pr, stop = probe_mod.LatencyProbe(a.flips), threading.Event()
            t = threading.Thread(target=supervise, args=(a, rect, pr, stop), daemon=True)
            t.start()
            measure_ui.run_flips(rect, pr.on_flip, lambda: pr.done or not t.is_alive(), clock.now_us)
            stop.set()
            t.join(5)
            print(pr.report(), flush=True)
        return
    if a.command == "probe":
        from . import video
        log(f"虚拟屏 ddagrab output_idx={video.find_output(a.ffmpeg, WIDTH, HEIGHT)}，桌面矩形 {rect}")
        return
    supervise(a, rect)


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: 跑全部测试，确认通过**

Run（WSL）: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -4`
Expected: `Ran 132 tests`，`OK (skipped=6)`。

Run（Windows）: `WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc" 2>&1 | tail -4`
Expected: `Ran 132 tests`，`OK`，没有跳过。

Run: `grep -rn --include="*.py" "run_once" pc/`
Expected: 没有输出。

实施者不要运行 `python -m usbscreen run` 或 `measure latency`。到这里电脑端是第 2 版协议，iPad 上还是第 1 版 App，真要运行会每分钟记一次「iPad 上的 App 版本过旧」，属预期；使用者在任务 13 之前继续用旧提交的电脑端。

- [ ] **Step 5: 提交**

```bash
git add pc/usbscreen/__main__.py pc/tests/test_main_supervise.py
git commit -m "Supervisor: device events, fast reconnect, old-app notice, measure latency" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

### Task 9: iPad 端纯逻辑包（协议解析、对时、显示节奏统计）和 `swift test`

**Files:**
- Create: `ios/Core/Package.swift`
- Create: `ios/Core/Sources/USBScreenCore/Wire.swift`
- Create: `ios/Core/Sources/USBScreenCore/ClockSync.swift`
- Create: `ios/Core/Sources/USBScreenCore/PacingStats.swift`
- Create: `ios/Core/Tests/USBScreenCoreTests/CoreTests.swift`
- Modify: `ios/project.yml`
- Modify: `.github/workflows/build-ios.yml`

**Interfaces:**
- Consumes: `shared/protocol-v2-vectors.json`（任务 1）。
- Produces（这三个文件直接编进 App 的 target，App 里不用 `import`；类型都是 internal）:
  - `enum Msg: UInt8`：`cursor=1 ping=2 pong=3 video=4 stats=5 hello=8 keyframe=9 pause=10 resume=11 ack=12 measure=13 measureResult=14 bye=15 config=16`
  - 结构体：`CursorMsg(x: Float, y: Float, visible: Bool, t: UInt64)`、`PingMsg(seq: UInt32, t: UInt64)`、`PongMsg(seq, t, tRx)`、`MeasureMsg(mode: UInt8, rect: [UInt16]?)`、`ConfigMsg(epoch: UInt16, width: UInt16, height: UInt16, fps: UInt8, matrix: UInt8, fullRange: UInt8, sps: Data, pps: Data)`、`FrameMsg(epoch: UInt16, seq: UInt32, flags: UInt8, tOut: UInt64, damage: Data, nals: Data)`（`nals` 是带 4 字节长度前缀的 NAL，原样；`isIDR`）。
  - `enum Wire`：`version = 2`、`maxLength = 4194304`、`headerSize = 5`；`header(Data) -> (type: UInt8, length: Int)?`；`message(Msg, Data) -> Data`；发出用：`ping(seq:t:)`、`pong(seq:t:tRx:)`、`keyframe(reason:code:epoch:)`、`pause(reason:)`、`resume()`、`ack(epoch:seq:tRecv:tDecoded:tPresent:)`、`luma(epoch:seq:luma:tRecv:tDecoded:tPresent:)`、`bye(reason:text:)`、`stats([String: Any])`、`hello([String: Any])`，都返回完整的一条消息；收到用：`parseHello`、`parseCursor`、`parsePing`、`parsePong`、`parseMeasure`、`parseConfig`、`parseFrame`，参数是消息内容（不含头），不合法返回 `nil`；`isNewer(_ epoch: UInt16, than: UInt16) -> Bool`。
  - `struct ClockSync`：`mutating onPong(tSend:tRxRemote:now:) -> Int64?`、`offsetUs: Int64?`（电脑时钟 − iPad 时钟）、`mutating reset()`。
  - `struct PacingStats`：`mutating tick(newFrames:)`、`frameArrived(at:)`、`cursorDelay(ms:)`、`inflight(_:)`、`take() -> [String: Any]`（键：`ticks0 ticks1 ticks2p gap_max arrive_ms_p50 arrive_ms_p95 arrive_ms_max inflight_max cursor_ms_p50 cursor_ms_p95 cursor_ms_max`）；`static percentile(_:_:)`。
  - CI：`build-ios` 工作流多一个 `core-tests` 任务，在 `ios/Core` 里跑 `swift test`。

本机（WSL）没有 Swift，这个任务的测试只能在 GitHub Actions 上跑。实施者写完后推送、看 CI 结果；编译或测试失败就按报错改，直到 `core-tests` 和 `build` 两个任务都绿。改动要保持本任务「Produces」里的名字和签名不变（后面的任务照着它写）。

- [ ] **Step 1: 写包描述和测试**

`ios/Core/Package.swift`：

```swift
// swift-tools-version:5.5
import PackageDescription

// 不依赖 UIKit 的纯逻辑：协议编解码、对时、显示节奏统计。
// App 直接把 Sources/USBScreenCore 里的文件编进自己的 target（见 ios/project.yml）；这个包只为了在 macOS 上跑 swift test。
let package = Package(
    name: "USBScreenCore",
    targets: [
        .target(name: "USBScreenCore", path: "Sources/USBScreenCore"),
        .testTarget(name: "USBScreenCoreTests", dependencies: ["USBScreenCore"], path: "Tests/USBScreenCoreTests"),
    ]
)
```

`ios/Core/Tests/USBScreenCoreTests/CoreTests.swift`：

```swift
import XCTest
@testable import USBScreenCore

private func hex(_ s: String) -> Data {
    var d = Data()
    var i = s.startIndex
    while i < s.endIndex {
        let j = s.index(i, offsetBy: 2)
        d.append(UInt8(s[i..<j], radix: 16)!)
        i = j
    }
    return d
}

final class VectorTests: XCTestCase {
    private var vectors: [String: [String: Any]] = [:]

    override func setUp() {
        // ios/Core/Tests/USBScreenCoreTests/CoreTests.swift → 仓库根的 shared/
        var url = URL(fileURLWithPath: #file)
        for _ in 0..<5 { url.deleteLastPathComponent() }
        url.appendPathComponent("shared/protocol-v2-vectors.json")
        let list = try! JSONSerialization.jsonObject(with: Data(contentsOf: url)) as! [[String: Any]]
        for v in list { vectors[v["name"] as! String] = v }
    }

    private func message(_ name: String) -> Data { return hex(vectors[name]!["hex"] as! String) }
    private func payload(_ name: String) -> Data { return message(name).dropFirst(Wire.headerSize) }
    private func field(_ name: String, _ key: String) -> UInt64 {
        return ((vectors[name]!["fields"] as! [String: Any])[key] as! NSNumber).uint64Value
    }

    func testAllFourteenVectorsPresent() {
        XCTAssertEqual(vectors.count, 14)
    }

    func testHeader() {
        let h = Wire.header(message("ack").prefix(Wire.headerSize))!
        XCTAssertEqual(h.type, Msg.ack.rawValue)
        XCTAssertEqual(h.length, 30)
        XCTAssertNil(Wire.header(Data([1, 2])))
    }

    func testMessagesTheIpadSendsMatchSharedBytes() {
        let t = field("ping", "t")
        XCTAssertEqual(Wire.ping(seq: 7, t: t), message("ping"))
        XCTAssertEqual(Wire.pong(seq: 7, t: t, tRx: t + 1), message("pong"))
        XCTAssertEqual(Wire.keyframe(reason: 1, code: -12909, epoch: 3), message("keyframe"))
        XCTAssertEqual(Wire.pause(reason: 1), message("pause"))
        XCTAssertEqual(Wire.resume(), message("resume"))
        XCTAssertEqual(Wire.ack(epoch: 3, seq: 258, tRecv: t, tDecoded: t + 2, tPresent: t + 3), message("ack"))
        XCTAssertEqual(Wire.luma(epoch: 3, seq: 258, luma: 200, tRecv: t, tDecoded: t + 2, tPresent: t + 3), message("luma"))
        XCTAssertEqual(Wire.bye(reason: 2, text: "被新会话顶掉"), message("bye"))
    }

    func testMessagesTheIpadReceivesParseToSharedFields() {
        let t = field("cursor", "t")
        // payload() 返回的是起点不为 0 的切片，顺带验证解析不依赖下标从 0 开始
        XCTAssertEqual(Wire.parseCursor(payload("cursor")), CursorMsg(x: 0.25, y: 0.5, visible: true, t: t))
        XCTAssertEqual(Wire.parsePing(payload("ping")), PingMsg(seq: 7, t: t))
        XCTAssertEqual(Wire.parsePong(payload("pong")), PongMsg(seq: 7, t: t, tRx: t + 1))
        XCTAssertEqual(Wire.parseMeasure(payload("measure_luma_on")), MeasureMsg(mode: 1, rect: nil))
        XCTAssertEqual(Wire.parseMeasure(payload("measure_rect")), MeasureMsg(mode: 2, rect: [10, 20, 300, 400]))
        XCTAssertEqual(Wire.parseConfig(payload("config")),
                       ConfigMsg(epoch: 3, width: 1600, height: 1200, fps: 60, matrix: 0, fullRange: 0,
                                 sps: hex("6764002a"), pps: hex("68ee3c80")))
        let f = Wire.parseFrame(payload("frame"))!
        XCTAssertEqual(f.epoch, 3); XCTAssertEqual(f.seq, 258); XCTAssertTrue(f.isIDR)
        XCTAssertEqual(f.tOut, t); XCTAssertEqual(f.damage, Data())
        XCTAssertEqual(f.nals, hex("000000046588840a00000003419a02"))
        let h = Wire.parseHello(payload("hello"))!
        XCTAssertEqual(h["protocol"] as? Int, 2)
        XCTAssertEqual(h["role"] as? String, "control")
        XCTAssertEqual(h["session"] as? String, "9f3a5c0211aa77e0")
    }

    func testMalformedPayloadsGiveNil() {
        XCTAssertNil(Wire.parseCursor(Data([0, 0, 0])))
        XCTAssertNil(Wire.parsePing(Data()))
        XCTAssertNil(Wire.parsePong(Data(count: 19)))
        XCTAssertNil(Wire.parseMeasure(Data()))
        XCTAssertNil(Wire.parseConfig(Data(count: 9)))
        XCTAssertNil(Wire.parseConfig(payload("config").dropLast(1)))
        XCTAssertNil(Wire.parseFrame(Data(count: 3)))
        XCTAssertNil(Wire.parseFrame(payload("frame").dropLast(1)))   // 最后一个 NAL 被截断
        XCTAssertNil(Wire.parseHello(Data("[1]".utf8)))
        XCTAssertNil(Wire.parseHello(Data("{oops".utf8)))
    }

    func testHelloAndStatsAreJSONObjects() {
        let m = Wire.hello(["protocol": 2, "role": "video"])
        XCTAssertEqual(m.first, Msg.hello.rawValue)
        XCTAssertEqual(Wire.parseHello(m.dropFirst(Wire.headerSize))?["role"] as? String, "video")
        XCTAssertEqual(Wire.stats(["decode_fps": 60]).first, Msg.stats.rawValue)
    }

    func testEpochOrderingWithWraparound() {
        XCTAssertTrue(Wire.isNewer(4, than: 3))
        XCTAssertFalse(Wire.isNewer(3, than: 3))
        XCTAssertFalse(Wire.isNewer(2, than: 3))
        XCTAssertTrue(Wire.isNewer(1, than: 65535))
        XCTAssertFalse(Wire.isNewer(65535, than: 1))
    }
}

final class ClockSyncTests: XCTestCase {
    func testOffsetFromFourTimestamps() {
        var c = ClockSync()
        XCTAssertNil(c.offsetUs)
        XCTAssertEqual(c.onPong(tSend: 1000, tRxRemote: 501_500, now: 2000), 1000)
        XCTAssertEqual(c.offsetUs, 500_000)
    }

    func testShortestRoundTripOfLastTenWins() {
        var c = ClockSync()
        c.onPong(tSend: 0, tRxRemote: 100_050, now: 100)
        c.onPong(tSend: 1000, tRxRemote: 109_000, now: 9000)
        XCTAssertEqual(c.offsetUs, 100_000)
        for i in 0..<10 {
            let b = UInt64(10_000 * i)
            c.onPong(tSend: b, tRxRemote: b + 200_150, now: b + 300)
        }
        XCTAssertEqual(c.offsetUs, 200_000)
    }

    func testNegativeRoundTripIgnoredAndReset() {
        var c = ClockSync()
        XCTAssertNil(c.onPong(tSend: 5000, tRxRemote: 1, now: 4000))
        XCTAssertNil(c.offsetUs)
        c.onPong(tSend: 0, tRxRemote: 50, now: 100)
        c.reset()
        XCTAssertNil(c.offsetUs)
    }
}

final class PacingStatsTests: XCTestCase {
    func testTickBucketsAndLongestGap() {
        var s = PacingStats()
        for n in [1, 1, 0, 0, 0, 2, 1, 0, 3] { s.tick(newFrames: n) }
        let d = s.take()
        XCTAssertEqual(d["ticks0"] as? Int, 4)
        XCTAssertEqual(d["ticks1"] as? Int, 3)
        XCTAssertEqual(d["ticks2p"] as? Int, 2)
        XCTAssertEqual(d["gap_max"] as? Int, 3)
    }

    func testGapContinuesAcrossTake() {
        var s = PacingStats()
        s.tick(newFrames: 0); s.tick(newFrames: 0)
        _ = s.take()
        s.tick(newFrames: 0)
        XCTAssertEqual(s.take()["gap_max"] as? Int, 3)
    }

    func testArrivalIntervalsCursorAndInflight() {
        var s = PacingStats()
        for t in [1.000, 1.016, 1.033, 1.083] { s.frameArrived(at: t) }
        s.cursorDelay(ms: 8); s.cursorDelay(ms: 12); s.cursorDelay(ms: 30)
        s.inflight(2); s.inflight(4); s.inflight(1)
        let d = s.take()
        XCTAssertEqual(d["arrive_ms_p50"] as! Double, 17, accuracy: 0.01)
        XCTAssertEqual(d["arrive_ms_max"] as! Double, 50, accuracy: 0.01)
        XCTAssertEqual(d["cursor_ms_p50"] as! Double, 12, accuracy: 0.01)
        XCTAssertEqual(d["cursor_ms_p95"] as! Double, 30, accuracy: 0.01)
        XCTAssertEqual(d["cursor_ms_max"] as! Double, 30, accuracy: 0.01)
        XCTAssertEqual(d["inflight_max"] as? Int, 4)
        let empty = s.take()
        XCTAssertEqual(empty["arrive_ms_p95"] as! Double, 0, accuracy: 0.01)
        XCTAssertEqual(empty["inflight_max"] as? Int, 0)
    }

    func testPercentileNearestRank() {
        let v = (1...100).map(Double.init)
        XCTAssertEqual(PacingStats.percentile(v, 50), 50)
        XCTAssertEqual(PacingStats.percentile(v, 99), 99)
        XCTAssertEqual(PacingStats.percentile([7], 99), 7)
        XCTAssertEqual(PacingStats.percentile([], 50), 0)
    }
}
```

- [ ] **Step 2: 写实现**

`ios/Core/Sources/USBScreenCore/Wire.swift`：

```swift
import Foundation

/// 协议第 2 版的消息类型。每条消息：类型 u8 + 长度 u32 大端 + 内容；多字节整数一律大端。
enum Msg: UInt8 {
    case cursor = 1, ping = 2, pong = 3, video = 4, stats = 5
    case hello = 8, keyframe = 9, pause = 10, resume = 11, ack = 12
    case measure = 13, measureResult = 14, bye = 15, config = 16
}

struct CursorMsg: Equatable { var x: Float; var y: Float; var visible: Bool; var t: UInt64 }
struct PingMsg: Equatable { var seq: UInt32; var t: UInt64 }
struct PongMsg: Equatable { var seq: UInt32; var t: UInt64; var tRx: UInt64 }
struct MeasureMsg: Equatable { var mode: UInt8; var rect: [UInt16]? }
struct ConfigMsg: Equatable {
    var epoch: UInt16; var width: UInt16; var height: UInt16; var fps: UInt8
    var matrix: UInt8; var fullRange: UInt8; var sps: Data; var pps: Data
}
struct FrameMsg: Equatable {
    var epoch: UInt16; var seq: UInt32; var flags: UInt8; var tOut: UInt64
    var damage: Data
    var nals: Data  // 带 4 字节长度前缀的 NAL，原样，可直接交给解码器
    var isIDR: Bool { return flags & 1 != 0 }
}

/// 按大端顺序读字段；越界时各方法返回 nil。
struct ByteReader {
    private let d: Data
    private var i: Int
    init(_ data: Data) { d = data; i = data.startIndex }
    var remaining: Int { return d.endIndex - i }

    mutating func u8() -> UInt8? {
        guard remaining >= 1 else { return nil }
        defer { i += 1 }
        return d[i]
    }
    private mutating func uint(_ n: Int) -> UInt64? {
        guard remaining >= n else { return nil }
        var v: UInt64 = 0
        for k in 0..<n { v = v << 8 | UInt64(d[i + k]) }
        i += n
        return v
    }
    mutating func u16() -> UInt16? { return uint(2).map { UInt16($0) } }
    mutating func u32() -> UInt32? { return uint(4).map { UInt32($0) } }
    mutating func u64() -> UInt64? { return uint(8) }
    mutating func f32() -> Float? { return u32().map { Float(bitPattern: $0) } }
    mutating func bytes(_ n: Int) -> Data? {
        guard n >= 0, remaining >= n else { return nil }
        defer { i += n }
        return d.subdata(in: i..<(i + n))
    }
    mutating func rest() -> Data { return bytes(remaining) ?? Data() }
}

struct ByteWriter {
    var data = Data()
    mutating func u8(_ v: UInt8) { data.append(v) }
    mutating func u16(_ v: UInt16) { data.append(UInt8(v >> 8)); data.append(UInt8(v & 0xFF)) }
    mutating func u32(_ v: UInt32) { for s in [24, 16, 8, 0] { data.append(UInt8((v >> UInt32(s)) & 0xFF)) } }
    mutating func u64(_ v: UInt64) { for s in [56, 48, 40, 32, 24, 16, 8, 0] { data.append(UInt8((v >> UInt64(s)) & 0xFF)) } }
    mutating func i32(_ v: Int32) { u32(UInt32(bitPattern: v)) }
}

enum Wire {
    static let version = 2
    static let maxLength = 4 * 1024 * 1024  // 单条消息内容的长度上限，超过即断开该连接
    static let headerSize = 5

    /// 5 字节消息头 → (类型, 内容长度)
    static func header(_ h: Data) -> (type: UInt8, length: Int)? {
        var r = ByteReader(h)
        guard let t = r.u8(), let n = r.u32() else { return nil }
        return (t, Int(n))
    }

    static func message(_ type: Msg, _ payload: Data = Data()) -> Data {
        var w = ByteWriter()
        w.u8(type.rawValue); w.u32(UInt32(payload.count))
        w.data.append(payload)
        return w.data
    }

    // MARK: iPad 发出的消息（返回完整的一条消息）
    static func ping(seq: UInt32, t: UInt64) -> Data {
        var w = ByteWriter(); w.u32(seq); w.u64(t)
        return message(.ping, w.data)
    }
    static func pong(seq: UInt32, t: UInt64, tRx: UInt64) -> Data {
        var w = ByteWriter(); w.u32(seq); w.u64(t); w.u64(tRx)
        return message(.pong, w.data)
    }
    static func keyframe(reason: UInt8, code: Int32, epoch: UInt16) -> Data {
        var w = ByteWriter(); w.u8(reason); w.i32(code); w.u16(epoch)
        return message(.keyframe, w.data)
    }
    static func pause(reason: UInt8) -> Data { return message(.pause, Data([reason])) }
    static func resume() -> Data { return message(.resume) }
    static func ack(epoch: UInt16, seq: UInt32, tRecv: UInt64, tDecoded: UInt64, tPresent: UInt64) -> Data {
        var w = ByteWriter(); w.u16(epoch); w.u32(seq); w.u64(tRecv); w.u64(tDecoded); w.u64(tPresent)
        return message(.ack, w.data)
    }
    static func luma(epoch: UInt16, seq: UInt32, luma: UInt8, tRecv: UInt64, tDecoded: UInt64, tPresent: UInt64) -> Data {
        var w = ByteWriter(); w.u8(1); w.u16(epoch); w.u32(seq); w.u8(luma); w.u64(tRecv); w.u64(tDecoded); w.u64(tPresent)
        return message(.measureResult, w.data)
    }
    static func bye(reason: UInt8, text: String) -> Data {
        var p = Data([reason]); p.append(Data(text.utf8))
        return message(.bye, p)
    }
    static func stats(_ fields: [String: Any]) -> Data {
        return message(.stats, (try? JSONSerialization.data(withJSONObject: fields)) ?? Data("{}".utf8))
    }
    static func hello(_ fields: [String: Any]) -> Data {
        return message(.hello, (try? JSONSerialization.data(withJSONObject: fields)) ?? Data("{}".utf8))
    }

    // MARK: iPad 收到的消息（参数是消息内容，不含 5 字节头；内容不合法返回 nil）
    static func parseHello(_ p: Data) -> [String: Any]? {
        return (try? JSONSerialization.jsonObject(with: p)) as? [String: Any]
    }
    static func parseCursor(_ p: Data) -> CursorMsg? {
        var r = ByteReader(p)
        guard let x = r.f32(), let y = r.f32(), let v = r.u8(), let t = r.u64() else { return nil }
        return CursorMsg(x: x, y: y, visible: v != 0, t: t)
    }
    static func parsePing(_ p: Data) -> PingMsg? {
        var r = ByteReader(p)
        guard let seq = r.u32(), let t = r.u64() else { return nil }
        return PingMsg(seq: seq, t: t)
    }
    static func parsePong(_ p: Data) -> PongMsg? {
        var r = ByteReader(p)
        guard let seq = r.u32(), let t = r.u64(), let tRx = r.u64() else { return nil }
        return PongMsg(seq: seq, t: t, tRx: tRx)
    }
    static func parseMeasure(_ p: Data) -> MeasureMsg? {
        var r = ByteReader(p)
        guard let mode = r.u8() else { return nil }
        if r.remaining >= 8, let x = r.u16(), let y = r.u16(), let w = r.u16(), let h = r.u16() {
            return MeasureMsg(mode: mode, rect: [x, y, w, h])
        }
        return MeasureMsg(mode: mode, rect: nil)
    }
    static func parseConfig(_ p: Data) -> ConfigMsg? {
        var r = ByteReader(p)
        guard let epoch = r.u16(), let width = r.u16(), let height = r.u16(), let fps = r.u8(),
              let matrix = r.u8(), let full = r.u8(),
              let n = r.u16(), let sps = r.bytes(Int(n)), let m = r.u16(), let pps = r.bytes(Int(m)) else { return nil }
        return ConfigMsg(epoch: epoch, width: width, height: height, fps: fps, matrix: matrix, fullRange: full, sps: sps, pps: pps)
    }
    static func parseFrame(_ p: Data) -> FrameMsg? {
        var r = ByteReader(p)
        guard let epoch = r.u16(), let seq = r.u32(), let flags = r.u8(), let tOut = r.u64(),
              let dlen = r.u16(), let damage = r.bytes(Int(dlen)) else { return nil }
        let nals = r.rest()
        var check = ByteReader(nals)  // 长度前缀必须正好把剩下的字节用完
        while check.remaining > 0 {
            guard let n = check.u32(), check.bytes(Int(n)) != nil else { return nil }
        }
        return FrameMsg(epoch: epoch, seq: seq, flags: flags, tOut: tOut, damage: damage, nals: nals)
    }

    /// 世代号是否比当前的新（u16 回绕按序号比较）。
    static func isNewer(_ epoch: UInt16, than current: UInt16) -> Bool {
        let d = epoch &- current
        return d != 0 && d < 0x8000
    }
}
```

`ios/Core/Sources/USBScreenCore/ClockSync.swift`：

```swift
import Foundation

/// 靠心跳估算两端时钟偏移：offsetUs = 对方（电脑）时钟 − 本端（iPad）时钟，单位微秒。
/// 每次心跳应答给一个样本，取最近 keep 次里往返最短的那次。调用方自己加锁。
struct ClockSync {
    private var samples: [(rtt: Int64, offset: Int64)] = []
    private let keep: Int

    init(keep: Int = 10) { self.keep = keep }

    /// tSend：本端发请求的时刻；tRxRemote：对方收到请求的时刻（对方时钟）；now：本端收到应答的时刻。
    /// 返回这次往返的微秒数；往返为负（时刻对不上）返回 nil，不计入样本。
    @discardableResult
    mutating func onPong(tSend: UInt64, tRxRemote: UInt64, now: UInt64) -> Int64? {
        let rtt = Int64(now) - Int64(tSend)
        if rtt < 0 { return nil }
        samples.append((rtt, Int64(tRxRemote) - (Int64(tSend) + rtt / 2)))
        if samples.count > keep { samples.removeFirst() }
        return rtt
    }

    var offsetUs: Int64? {
        return samples.min(by: { $0.rtt < $1.rtt })?.offset
    }

    mutating func reset() { samples.removeAll() }
}
```

`ios/Core/Sources/USBScreenCore/PacingStats.swift`：

```swift
import Foundation

/// 显示节奏统计（规格 4.2）：每个刷新周期新解出几帧、解码回调的间隔、光标延迟。调用方自己加锁。
struct PacingStats {
    private(set) var ticks0 = 0, ticks1 = 0, ticks2p = 0
    private(set) var gapMax = 0
    private(set) var inflightMax = 0
    private var gap = 0                 // 当前连续没有新帧的周期数，跨秒延续
    private var lastArrival: Double?    // 上一次解码回调的时刻（秒），跨秒延续
    private var arrivals: [Double] = [] // 解码回调间隔，毫秒
    private var cursor: [Double] = []   // 光标从钩子时刻到下一个刷新时刻，毫秒

    /// 每个刷新周期调用一次；newFrames 是上个周期以来新解出的帧数。
    mutating func tick(newFrames: Int) {
        if newFrames == 0 {
            ticks0 += 1; gap += 1; gapMax = max(gapMax, gap)
        } else {
            gap = 0
            if newFrames == 1 { ticks1 += 1 } else { ticks2p += 1 }
        }
    }

    /// 每个解码回调调用一次，t 是秒。
    mutating func frameArrived(at t: Double) {
        if let last = lastArrival { arrivals.append((t - last) * 1000) }
        lastArrival = t
    }

    mutating func cursorDelay(ms: Double) { cursor.append(ms) }
    mutating func inflight(_ n: Int) { inflightMax = max(inflightMax, n) }

    /// 最近秩法分位数，p 取 0~100；空数组返回 0。
    static func percentile(_ values: [Double], _ p: Double) -> Double {
        if values.isEmpty { return 0 }
        let s = values.sorted()
        let k = max(1, Int((p / 100 * Double(s.count)).rounded(.up)))
        return s[min(k, s.count) - 1]
    }

    private static func r2(_ v: Double) -> Double { return (v * 100).rounded() / 100 }

    /// 取走这一秒的统计（规格 9.6 的字段名）并清零；连续无新帧的计数和上一帧到达时刻不清。
    mutating func take() -> [String: Any] {
        let out: [String: Any] = [
            "ticks0": ticks0, "ticks1": ticks1, "ticks2p": ticks2p, "gap_max": gapMax,
            "arrive_ms_p50": PacingStats.r2(PacingStats.percentile(arrivals, 50)),
            "arrive_ms_p95": PacingStats.r2(PacingStats.percentile(arrivals, 95)),
            "arrive_ms_max": PacingStats.r2(arrivals.max() ?? 0),
            "inflight_max": inflightMax,
            "cursor_ms_p50": PacingStats.r2(PacingStats.percentile(cursor, 50)),
            "cursor_ms_p95": PacingStats.r2(PacingStats.percentile(cursor, 95)),
            "cursor_ms_max": PacingStats.r2(cursor.max() ?? 0),
        ]
        ticks0 = 0; ticks1 = 0; ticks2p = 0; gapMax = gap; inflightMax = 0
        arrivals.removeAll(); cursor.removeAll()
        return out
    }
}
```

- [ ] **Step 3: 把 Core 编进 App，CI 加 `swift test`**

`ios/project.yml`：把

```yaml
    sources: [Sources]
```

改成

```yaml
    sources: [Sources, Core/Sources/USBScreenCore]
```

`.github/workflows/build-ios.yml`，两处改动：

（a）触发路径加上样例文件。把

```yaml
    paths: ["ios/**", ".github/workflows/build-ios.yml"]
```

改成

```yaml
    paths: ["ios/**", "shared/**", ".github/workflows/build-ios.yml"]
```

（b）在 `jobs:` 下面、`  build:` 的上方插入一个任务：

```yaml
  core-tests:
    runs-on: macos-15
    steps:
      - uses: actions/checkout@v4
      - name: Select Xcode
        run: sudo xcode-select -s /Applications/Xcode_16.4.app && swift --version
      - name: Core unit tests (no device, no simulator)
        run: cd ios/Core && swift test
```

- [ ] **Step 4: 提交、推送、看 CI**

```bash
git add ios/Core ios/project.yml .github/workflows/build-ios.yml
git commit -m "iOS core package: protocol v2 wire format, clock sync, pacing stats, with swift test in CI" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push origin HEAD:main
```

Run: `gh run list --workflow build-ios --limit 1`
然后: `gh run watch <上一条命令列出的运行号> --exit-status`
Expected: `core-tests` 和 `build` 都成功。`core-tests` 的日志里有 `Executed 14 tests, with 0 failures`。

macOS 机器排队超过 15 分钟或运行被取消：`gh run rerun <运行号>`，不要改代码。
测试或编译失败：`gh run view <运行号> --log-failed | tail -60` 看报错，改完再提交、推送，直到两个任务都绿。报告里写明改了什么、为什么。

---

### Task 10: iPad 传输层——多连接与握手、心跳、按世代解码、帧回报

**Files:**
- Modify: `ios/Sources/Server.swift`（整个文件替换）
- Modify: `ios/Sources/VideoDecoder.swift`（整个文件替换）
- Modify: `ios/Sources/App.swift`（整个文件替换）

**Interfaces:**
- Consumes（任务 9，已编进同一个 target）：`Msg`、`Wire.*`、`CursorMsg`、`PingMsg`、`PongMsg`、`MeasureMsg`、`ConfigMsg`、`FrameMsg`、`ClockSync`。协议行为见本计划开头的「协议第 2 版速查」。
- Produces:
  - `func nowUs() -> UInt64`（全局，`CACurrentMediaTime()` 的微秒数）。
  - `protocol ServerDelegate: AnyObject`：`serverStateChanged(_ text: String)`、`serverHelloFields() -> [String: Any]`、`serverControlUp()`、`serverControlDown()`、`serverCursor(_ c: CursorMsg)`、`serverMeasure(_ m: MeasureMsg)`、`serverConfig(_ c: ConfigMsg)`、`serverFrame(_ f: FrameMsg, tRecv: UInt64)`。
  - `final class Connection`：`send(_ message: Data)`、`shutdownNow()`、`closeNow()`、`setReceiveTimeout(seconds:)`、`readMessage() -> (type: UInt8, payload: Data)?`。
  - `final class Server`：`static let port: UInt16 = 27100`、`delegate`、`start()`、`sendControl(_ message: Data)`（会阻塞最多 200 ms，不在主线程调）、`hasControl: Bool`、`hasVideo: Bool`、`clockOffsetUs: Int64?`。
  - `final class VideoDecoder`：`struct Output { epoch: UInt16, seq: UInt32, tRecv: UInt64, tDecoded: UInt64, image: CVImageBuffer, luma: UInt8? }`；`struct Stats { fps, errors, dropped, lastError, inflightMax: Int; avgMs, maxMs: Double }`；`onFrame: ((Output) -> Void)?`；`onNeedKeyframe: ((UInt8, Int32, UInt16) -> Void)?`（reason、code、epoch）；`probeLuma: Bool`；`configure(_ c: ConfigMsg)`、`decode(_ f: FrameMsg, tRecv: UInt64)`、`reset()`、`invalidate()`、`checkStall(active: Bool)`、`takeStats() -> Stats`。
  - `App.swift` 本任务的版本只接传输：两条连接、解码、显示、帧回报、每秒统计（`decode_fps decode_errors decode_ms_avg decode_ms_max dropped last_error inflight_max`）、光标。暂停与恢复、显示节奏、亮度探测在任务 11。

iPad 端行为（规格 5.1、5.5、8.1、9.2～9.4），代码里都有，审查时逐条对：

- 每条连接一个读线程。读到的第一条必须是握手；不是握手，或 1 秒内没等到：关掉；第一条不是握手时屏幕提示「请更新电脑端」。
- 回握手时 `role` 照抄对方的；`protocol` 不是 2：发「再见」（reason 1），提示「请更新电脑端」或「请更新 iPad App」（谁的版本低提示谁），关掉。
- 新的控制连接进来：记下它的 `session`，给旧控制连接发「再见」（reason 2）并关掉旧会话的全部连接。
- 画面连接的 `session` 和当前控制连接对不上：发「再见」（reason 3），关掉。
- 控制连接：收到心跳请求回应答（带收到时刻）；收到应答只更新对时，不回任何东西；每秒发一条心跳请求；3 秒内没收到任何消息就断开；控制连接断开时把画面连接一并关掉。
- 画面配置：世代号比当前新就重建解码会话并等完整帧；帧的世代号不是当前世代就丢弃。新的控制会话把记着的世代号清掉（电脑端每个会话从 1 数）。
- 每解完一帧，在主线程交给显示图层后，在控制连接上发帧回报（三个时刻；没显示的 `t_present` 填 0）。发送一律走 `sendQueue`，主线程和解码线程不碰 socket。
- 解码出错：进入等完整帧，发「要完整帧」（reason 1、系统错误码、世代号），同一帧的错误只算一次，500 ms 内不重复发。
- 连续 10 次 `accept` 失败就重建监听；断开时清掉显示里的旧画面。

- [ ] **Step 1: 写 `Server.swift`**

`ios/Sources/Server.swift` 整个文件替换为：

```swift
import Foundation
import QuartzCore

/// 本端单调时钟的微秒数。和 CADisplayLink 的时间戳同一个时基。
func nowUs() -> UInt64 { return UInt64(CACurrentMediaTime() * 1_000_000) }

protocol ServerDelegate: AnyObject {
    /// 状态文字（任意线程）；空串表示控制连接已建立
    func serverStateChanged(_ text: String)
    /// 本端握手里除 protocol、role 之外的字段（任意线程）
    func serverHelloFields() -> [String: Any]
    /// 控制连接握手完成 / 结束（控制读线程）
    func serverControlUp()
    func serverControlDown()
    func serverCursor(_ c: CursorMsg)
    func serverMeasure(_ m: MeasureMsg)
    /// 画面连接上的消息（画面读线程）
    func serverConfig(_ c: ConfigMsg)
    func serverFrame(_ f: FrameMsg, tRecv: UInt64)
}

/// 一条连接：整条消息加锁发送，读线程独占接收。
final class Connection {
    let fd: Int32
    private let lock = NSLock()
    private var isOpen = true

    init(fd: Int32) { self.fd = fd }

    /// 发一条完整消息。超时且一个字节都没发出就丢掉这条；半截写入会让流错位，直接断开。
    func send(_ message: Data) {
        lock.lock(); defer { lock.unlock() }
        guard isOpen else { return }
        message.withUnsafeBytes { (raw: UnsafeRawBufferPointer) in
            var off = 0
            while off < message.count {
                let n = Darwin.send(fd, raw.baseAddress! + off, message.count - off, 0)
                if n <= 0 {
                    if off > 0 || (errno != EAGAIN && errno != EWOULDBLOCK) { shutdown(fd, SHUT_RDWR) }
                    return
                }
                off += n
            }
        }
    }

    /// 让读线程从 recv 里醒来并结束；真正的 close 由读线程在退出时做。
    func shutdownNow() {
        lock.lock(); defer { lock.unlock() }
        if isOpen { shutdown(fd, SHUT_RDWR) }
    }

    func closeNow() {
        lock.lock(); defer { lock.unlock() }
        if isOpen { isOpen = false; close(fd) }
    }

    func setReceiveTimeout(seconds: Int) {
        var tv = timeval(tv_sec: seconds, tv_usec: 0)
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
    }

    private func readExactly(_ count: Int) -> Data? {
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

    /// 读一条完整消息；连接断开、接收超时、长度超过上限都返回 nil（调用方随即结束这条连接）。
    func readMessage() -> (type: UInt8, payload: Data)? {
        guard let h = readExactly(Wire.headerSize), let head = Wire.header(h), head.length <= Wire.maxLength else { return nil }
        guard let p = head.length > 0 ? readExactly(head.length) : Data() else { return nil }
        return (head.type, p)
    }
}

/// 监听 27100。每条连接一个读线程，按握手里的 role 分成控制连接和画面连接；新会话顶掉旧会话。
final class Server {
    static let port: UInt16 = 27100
    weak var delegate: ServerDelegate?

    private let stateLock = NSLock()   // 保护下面四个
    private var session: String?
    private var control: Connection?
    private var video: Connection?
    private var clock = ClockSync()
    private var pingSeq: UInt32 = 0

    func start() {
        Thread.detachNewThread { [weak self] in self?.acceptLoop() }
        Thread.detachNewThread { [weak self] in self?.pingLoop() }
    }

    /// 在控制连接上发一条消息；控制连接不在时丢弃。会阻塞到发完或 200 ms 超时，不要在主线程调用。
    func sendControl(_ message: Data) {
        stateLock.lock(); let c = control; stateLock.unlock()
        c?.send(message)
    }

    var hasControl: Bool {
        stateLock.lock(); defer { stateLock.unlock() }
        return control != nil
    }

    var hasVideo: Bool {
        stateLock.lock(); defer { stateLock.unlock() }
        return video != nil
    }

    /// 电脑时钟 − iPad 时钟（微秒）；还没对时返回 nil。
    var clockOffsetUs: Int64? {
        stateLock.lock(); defer { stateLock.unlock() }
        return clock.offsetUs
    }

    /// 心跳请求每秒一次，只在控制连接上；应答由对方发回，在 runControl 里处理。
    private func pingLoop() {
        while true {
            usleep(1_000_000)
            stateLock.lock()
            let c = control
            pingSeq &+= 1
            let seq = pingSeq
            stateLock.unlock()
            c?.send(Wire.ping(seq: seq, t: nowUs()))
        }
    }

    /// 创建监听 socket；失败返回 -1（调用方稍后重试）
    private func makeListener() -> Int32 {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        if fd < 0 { return -1 }
        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = Server.port.bigEndian
        addr.sin_addr.s_addr = INADDR_ANY
        let bound = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
        if bound != 0 || listen(fd, 4) != 0 { close(fd); return -1 }
        return fd
    }

    private func acceptLoop() {
        var yes: Int32 = 1
        var listenFD: Int32 = -1
        while true {
            // 进后台后系统可能收走监听 socket：失效就重建
            while listenFD < 0 {
                listenFD = makeListener()
                if listenFD < 0 {
                    delegate?.serverStateChanged("监听端口 \(Server.port) 失败 errno=\(errno)，重试中")
                    usleep(500_000)
                }
            }
            if !hasControl { delegate?.serverStateChanged("等待电脑连接") }
            var failures = 0
            while true {
                let fd = accept(listenFD, nil, nil)
                if fd < 0 {
                    failures += 1
                    // 明确的失效错误，或者连续失败 10 次（约 1 秒）：重建监听
                    if errno == EBADF || errno == ECONNABORTED || errno == EINVAL || errno == ENOTSOCK || failures >= 10 {
                        close(listenFD); listenFD = -1; break
                    }
                    usleep(100_000); continue
                }
                failures = 0
                setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &yes, socklen_t(MemoryLayout<Int32>.size))
                setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, socklen_t(MemoryLayout<Int32>.size))
                var tv = timeval(tv_sec: 0, tv_usec: 200_000)
                setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))
                let conn = Connection(fd: fd)
                Thread.detachNewThread { [weak self] in
                    self?.serve(conn)
                    conn.closeNow()
                }
            }
        }
    }

    /// 握手，然后按 role 进入对应的读循环；返回时这条连接已经结束。
    private func serve(_ conn: Connection) {
        conn.setReceiveTimeout(seconds: 1)  // 握手最多等 1 秒
        guard let first = conn.readMessage() else { return }
        guard first.type == Msg.hello.rawValue, let peer = Wire.parseHello(first.payload),
              let role = peer["role"] as? String, let sid = peer["session"] as? String else {
            // 第一条不是握手：电脑端是没有握手的旧版
            delegate?.serverStateChanged("请更新电脑端")
            return
        }
        var mine = delegate?.serverHelloFields() ?? [:]
        mine["protocol"] = Wire.version
        mine["role"] = role
        conn.send(Wire.hello(mine))
        let theirs = peer["protocol"] as? Int ?? 0
        if theirs != Wire.version {
            conn.send(Wire.bye(reason: 1, text: "协议版本不一致"))
            delegate?.serverStateChanged(theirs < Wire.version ? "请更新电脑端" : "请更新 iPad App")
            return
        }
        switch role {
        case "control": runControl(conn, sid)
        case "video": runVideo(conn, sid)
        default: break  // 不认识的用途（比如以后的 tiles）：关掉
        }
    }

    private func runControl(_ conn: Connection, _ sid: String) {
        stateLock.lock()
        let oldControl = control, oldVideo = video
        session = sid; control = conn; video = nil
        clock.reset()
        stateLock.unlock()
        // 新的顶掉旧的：旧会话的全部连接关掉
        oldControl?.send(Wire.bye(reason: 2, text: "被新会话顶掉"))
        oldControl?.shutdownNow()
        oldVideo?.shutdownNow()
        conn.setReceiveTimeout(seconds: 3)  // 3 秒内控制连接上没收到任何消息就判定断线
        delegate?.serverControlUp()
        delegate?.serverStateChanged("")
        loop: while let m = conn.readMessage() {
            switch Msg(rawValue: m.type) {
            case .ping?:
                if let p = Wire.parsePing(m.payload) { conn.send(Wire.pong(seq: p.seq, t: p.t, tRx: nowUs())) }
            case .pong?:  // 应答不引出任何东西
                if let p = Wire.parsePong(m.payload) {
                    let now = nowUs()
                    stateLock.lock(); clock.onPong(tSend: p.t, tRxRemote: p.tRx, now: now); stateLock.unlock()
                }
            case .cursor?:
                if let c = Wire.parseCursor(m.payload) { delegate?.serverCursor(c) }
            case .measure?:
                if let me = Wire.parseMeasure(m.payload) { delegate?.serverMeasure(me) }
            case .bye?:
                break loop
            default:
                break  // 不认识的消息类型：跳过
            }
        }
        stateLock.lock()
        var orphan: Connection?
        let stillMine = control === conn
        if stillMine { control = nil; session = nil; orphan = video; video = nil }
        stateLock.unlock()
        orphan?.shutdownNow()  // 控制连接断：整个会话结束，画面连接一并关掉
        if stillMine {
            delegate?.serverControlDown()
            delegate?.serverStateChanged("连接断开，等待电脑重连")
        }
    }

    private func runVideo(_ conn: Connection, _ sid: String) {
        stateLock.lock()
        let ok = session == sid && control != nil
        let old = video
        if ok { video = conn }
        stateLock.unlock()
        guard ok else {
            conn.send(Wire.bye(reason: 3, text: "会话号对不上"))
            return
        }
        old?.shutdownNow()
        conn.setReceiveTimeout(seconds: 0)  // 画面连接不设接收超时：暂停和重新对齐之间本来就没有数据
        while let m = conn.readMessage() {
            let tRecv = nowUs()
            switch Msg(rawValue: m.type) {
            case .config?:
                if let c = Wire.parseConfig(m.payload) { delegate?.serverConfig(c) }
            case .video?:
                if let f = Wire.parseFrame(m.payload) { delegate?.serverFrame(f, tRecv: tRecv) }
            default:
                break
            }
        }
        stateLock.lock()
        if video === conn { video = nil }
        stateLock.unlock()
    }
}
```

- [ ] **Step 2: 写 `VideoDecoder.swift`**

`ios/Sources/VideoDecoder.swift` 整个文件替换为：

```swift
import Foundation
import VideoToolbox
import CoreMedia
import QuartzCore

/// 带长度前缀的 NAL → 硬件异步解码 → 回调交出画面。
/// 每个世代由一条「画面配置」开始：收到就重建解码会话，并等这个世代的完整帧。
final class VideoDecoder {
    struct Output {
        let epoch: UInt16, seq: UInt32
        let tRecv: UInt64, tDecoded: UInt64
        let image: CVImageBuffer
        let luma: UInt8?  // 画面中心 16×16 的亮度均值；没开亮度探测时为 nil
    }
    struct Stats {
        var fps = 0, errors = 0, dropped = 0, lastError = 0, inflightMax = 0
        var avgMs = 0.0, maxMs = 0.0
    }

    /// 每解出一帧调用一次（VideoToolbox 的线程）
    var onFrame: ((Output) -> Void)?
    /// 需要一个完整帧才能继续：reason 1 解码出错、2 会话建不起来、3 长时间无帧；code 是系统错误码；同一原因最多每 500 ms 一次
    var onNeedKeyframe: ((_ reason: UInt8, _ code: Int32, _ epoch: UInt16) -> Void)?
    /// 亮度探测开关（规格 4.1 甲）
    var probeLuma = false

    private let decodeLock = NSLock()  // configure / decode / invalidate / reset 互斥（它们可能来自先后两条画面连接的读线程）
    private var epoch: UInt16?
    private var format: CMVideoFormatDescription?
    private var session: VTDecompressionSession?

    private let lock = NSLock()        // 保护下面这些；解码回调在别的线程
    private var waitingForIDR = true
    private var frames = 0, errors = 0, dropped = 0, lastError: OSStatus = 0
    private var msTotal = 0.0, msMax = 0.0
    private var inflight = 0, inflightMax = 0
    private var lastRequest = 0.0
    private var lastGood = CACurrentMediaTime()

    func takeStats() -> Stats {
        lock.lock(); defer { lock.unlock() }
        let s = Stats(fps: frames, errors: errors, dropped: dropped, lastError: Int(lastError), inflightMax: inflightMax,
                      avgMs: frames > 0 ? msTotal / Double(frames) : 0, maxMs: msMax)
        frames = 0; errors = 0; dropped = 0; lastError = 0; msTotal = 0; msMax = 0; inflightMax = inflight
        return s
    }

    /// 新的控制会话：忘掉旧世代号（电脑端每个会话的世代从 1 重新数）。
    func reset() {
        decodeLock.lock(); defer { decodeLock.unlock() }
        teardown()
        epoch = nil
    }

    /// App 即将失去前台：主动丢掉解码会话（系统在后台会回收它，回来再用会报 -12903）。
    /// 回到前台后电脑会开新世代、先发画面配置，那时重建。
    func invalidate() {
        decodeLock.lock(); defer { decodeLock.unlock() }
        teardown()
    }

    private func teardown() {
        if let s = session {
            VTDecompressionSessionWaitForAsynchronousFrames(s)
            VTDecompressionSessionInvalidate(s)
        }
        session = nil; format = nil
        lock.lock(); waitingForIDR = true; inflight = 0; lock.unlock()
    }

    /// 画面配置：世代号比当前新（或还没有世代）就重建解码会话，进入「等完整帧」；旧世代的配置忽略。
    func configure(_ c: ConfigMsg) {
        decodeLock.lock(); defer { decodeLock.unlock() }
        if let e = epoch, !Wire.isNewer(c.epoch, than: e) { return }
        teardown()
        epoch = c.epoch
        lock.lock(); lastGood = CACurrentMediaTime(); lock.unlock()
        var fmt: CMFormatDescription?
        let sps = c.sps, pps = c.pps
        var st = sps.withUnsafeBytes { (s: UnsafeRawBufferPointer) -> OSStatus in
            pps.withUnsafeBytes { (p: UnsafeRawBufferPointer) -> OSStatus in
                let ptrs = [s.bindMemory(to: UInt8.self).baseAddress!, p.bindMemory(to: UInt8.self).baseAddress!]
                return CMVideoFormatDescriptionCreateFromH264ParameterSets(allocator: kCFAllocatorDefault, parameterSetCount: 2,
                                                                           parameterSetPointers: ptrs, parameterSetSizes: [sps.count, pps.count],
                                                                           nalUnitHeaderLength: 4, formatDescriptionOut: &fmt)
            }
        }
        if st == noErr, let f = fmt {
            let attrs: [CFString: Any] = [kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_420YpCbCr8BiPlanarFullRange,
                                          kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any]]
            var s: VTDecompressionSession?
            st = VTDecompressionSessionCreate(allocator: kCFAllocatorDefault, formatDescription: f, decoderSpecification: nil,
                                              imageBufferAttributes: attrs as CFDictionary, outputCallback: nil, decompressionSessionOut: &s)
            if st == noErr, let s = s {
                VTSessionSetProperty(s, key: kVTDecompressionPropertyKey_RealTime, value: kCFBooleanTrue)
                format = f; session = s
                return
            }
        }
        fail(status: st == noErr ? -1 : st, epoch: c.epoch, reason: 2)
    }

    /// 一帧。世代不是当前世代、还没有解码会话、或者在等完整帧而这帧不是：丢弃并计数。
    func decode(_ f: FrameMsg, tRecv: UInt64) {
        decodeLock.lock(); defer { decodeLock.unlock() }
        guard f.epoch == epoch, let session = session, let format = format, !f.nals.isEmpty else {
            lock.lock(); dropped += 1; lock.unlock()
            return
        }
        lock.lock()
        let waiting = waitingForIDR
        if waiting && !f.isIDR { dropped += 1 }
        lock.unlock()
        if waiting && !f.isIDR { return }

        var block: CMBlockBuffer?
        let count = f.nals.count
        guard CMBlockBufferCreateWithMemoryBlock(allocator: kCFAllocatorDefault, memoryBlock: nil, blockLength: count,
                                                 blockAllocator: kCFAllocatorDefault, customBlockSource: nil, offsetToData: 0,
                                                 dataLength: count, flags: 0, blockBufferOut: &block) == noErr, let bb = block
        else { fail(status: -2, epoch: f.epoch, reason: 1); return }
        _ = f.nals.withUnsafeBytes { CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, blockBuffer: bb, offsetIntoDestination: 0, dataLength: count) }
        var sample: CMSampleBuffer?
        var size = count
        guard CMSampleBufferCreateReady(allocator: kCFAllocatorDefault, dataBuffer: bb, formatDescription: format, sampleCount: 1,
                                        sampleTimingEntryCount: 0, sampleTimingArray: nil, sampleSizeEntryCount: 1,
                                        sampleSizeArray: &size, sampleBufferOut: &sample) == noErr, let sb = sample
        else { fail(status: -3, epoch: f.epoch, reason: 1); return }

        // 完整帧按序提交，其后的帧可以直接送入：先清「等完整帧」再提交，免得回调里的失败被后清的覆盖
        lock.lock()
        if f.isIDR { waitingForIDR = false }
        inflight += 1; inflightMax = max(inflightMax, inflight)
        lock.unlock()
        let t0 = CACurrentMediaTime()
        let epoch = f.epoch, seq = f.seq, probe = probeLuma
        var failed = false  // 同一帧的失败只算一次：提交返回错误时，回调可能也带着错误再来一次
        let st = VTDecompressionSessionDecodeFrame(session, sampleBuffer: sb, flags: [._EnableAsynchronousDecompression],
                                                   infoFlagsOut: nil) { [weak self] status, _, image, _, _ in
            guard let self = self else { return }
            let now = CACurrentMediaTime()
            self.lock.lock()
            self.inflight = max(0, self.inflight - 1)
            let already = failed
            if status != noErr || image == nil { failed = true }
            self.lock.unlock()
            if status == noErr, let image = image {
                self.lock.lock()
                self.frames += 1
                let ms = (now - t0) * 1000
                self.msTotal += ms; self.msMax = max(self.msMax, ms); self.lastGood = now
                self.lock.unlock()
                self.onFrame?(Output(epoch: epoch, seq: seq, tRecv: tRecv, tDecoded: nowUs(), image: image,
                                     luma: probe ? VideoDecoder.centerLuma(image) : nil))
            } else if !already {
                self.fail(status: status == noErr ? -4 : status, epoch: epoch, reason: 1)
            }
        }
        if st != noErr {
            lock.lock()
            let already = failed
            failed = true
            lock.unlock()
            if !already { fail(status: st, epoch: epoch, reason: 1) }
        }
    }

    /// 记一次错误，进入「等完整帧」，按 500 ms 限频向电脑要完整帧。
    private func fail(status: OSStatus, epoch: UInt16, reason: UInt8) {
        let now = CACurrentMediaTime()
        lock.lock()
        errors += 1; lastError = status; waitingForIDR = true
        let due = now - lastRequest >= 0.5
        if due { lastRequest = now }
        lock.unlock()
        if due { onNeedKeyframe?(reason, status, epoch) }
    }

    /// 每秒调用一次。active 为真（没暂停、画面连接在）时，连续 2 秒没有任何帧解码成功就要一次完整帧。
    func checkStall(active: Bool) {
        let now = CACurrentMediaTime()
        decodeLock.lock(); let e = epoch; decodeLock.unlock()
        lock.lock()
        if !active { lastGood = now }  // 暂停或没有画面连接的时间不算
        let due = active && e != nil && now - lastGood >= 2 && now - lastRequest >= 2
        if due { lastRequest = now }
        lock.unlock()
        if due, let e = e { onNeedKeyframe?(3, 0, e) }
    }

    /// 画面中心 16×16 像素的亮度均值（只读亮度面的 256 个字节）。
    static func centerLuma(_ image: CVImageBuffer) -> UInt8? {
        CVPixelBufferLockBaseAddress(image, .readOnly)
        defer { CVPixelBufferUnlockBaseAddress(image, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddressOfPlane(image, 0) else { return nil }
        let w = CVPixelBufferGetWidthOfPlane(image, 0), h = CVPixelBufferGetHeightOfPlane(image, 0)
        let stride = CVPixelBufferGetBytesPerRowOfPlane(image, 0)
        guard w >= 16, h >= 16 else { return nil }
        let p = base.assumingMemoryBound(to: UInt8.self)
        var sum = 0
        for y in (h / 2 - 8)..<(h / 2 + 8) {
            for x in (w / 2 - 8)..<(w / 2 + 8) { sum += Int(p[y * stride + x]) }
        }
        return UInt8(sum / 256)
    }
}
```

- [ ] **Step 3: 写 `App.swift`（传输版）**

`ios/Sources/App.swift` 整个文件替换为：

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
    private let sendQueue = DispatchQueue(label: "control.send")  // 所有发往电脑的消息都从这里发，主线程和解码线程不碰 socket
    private var lastStats = CACurrentMediaTime()
    private var videoSize = CGSize(width: 1600, height: 1200)  // 只在主线程读写

    override var prefersStatusBarHidden: Bool { return true }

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
        decoder.onFrame = { [weak self] out in self?.decoded(out) }
        decoder.onNeedKeyframe = { [weak self] reason, code, epoch in
            guard let self = self else { return }
            self.sendQueue.async { self.server.sendControl(Wire.keyframe(reason: reason, code: code, epoch: epoch)) }
        }
        server.delegate = self
        server.start()
        let link = CADisplayLink(target: self, selector: #selector(tick(_:)))
        link.add(to: .main, forMode: .common)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        videoLayer.frame = view.bounds
        status.frame = CGRect(x: 0, y: view.bounds.midY - 20, width: view.bounds.width, height: 40)
    }

    /// 每秒把解码统计发回电脑写日志
    @objc private func tick(_ link: CADisplayLink) {
        let now = link.timestamp
        guard now - lastStats >= 1 else { return }
        lastStats = now
        let s = decoder.takeStats()
        let fields: [String: Any] = [
            "decode_fps": s.fps, "decode_errors": s.errors,
            "decode_ms_avg": (s.avgMs * 100).rounded() / 100, "decode_ms_max": (s.maxMs * 100).rounded() / 100,
            "dropped": s.dropped, "last_error": s.lastError, "inflight_max": s.inflightMax,
        ]
        sendQueue.async { [server] in server.sendControl(Wire.stats(fields)) }
    }

    // MARK: 解码输出（VideoToolbox 的线程）

    private func decoded(_ out: VideoDecoder.Output) {
        var fmt: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: out.image, formatDescriptionOut: &fmt)
        var sample: CMSampleBuffer?
        if let f = fmt {
            var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: .invalid, decodeTimeStamp: .invalid)
            CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: out.image, formatDescription: f,
                                                     sampleTiming: &timing, sampleBufferOut: &sample)
        }
        if let sb = sample, let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: true), CFArrayGetCount(arr) > 0 {
            let dict = unsafeBitCast(CFArrayGetValueAtIndex(arr, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(dict, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                                 Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
        }
        let ready = sample
        DispatchQueue.main.async {
            var tPresent: UInt64 = 0  // 没显示的帧回报 0
            if let sb = ready {
                if self.videoLayer.status == .failed { self.videoLayer.flush() }
                self.videoLayer.enqueue(sb)
                tPresent = nowUs()
            }
            let ack = Wire.ack(epoch: out.epoch, seq: out.seq, tRecv: out.tRecv, tDecoded: out.tDecoded, tPresent: tPresent)
            self.sendQueue.async { [server = self.server] in server.sendControl(ack) }
        }
    }

    // MARK: ServerDelegate（网络线程）

    func serverStateChanged(_ text: String) {
        DispatchQueue.main.async { self.status.text = text; self.status.isHidden = text.isEmpty }
    }

    func serverHelloFields() -> [String: Any] {
        var sys = utsname()
        uname(&sys)
        let model = withUnsafeBytes(of: &sys.machine) { String(cString: $0.bindMemory(to: CChar.self).baseAddress!) }
        var fields: [String: Any] = ["model": model, "wifi_ip": "", "features": [String]()]
        fields["build"] = Bundle.main.object(forInfoDictionaryKey: "USBBuild") as? String ?? "dev"
        let read = {
            let px = UIScreen.main.nativeBounds.size
            fields["os"] = UIDevice.current.systemVersion
            fields["screen"] = [Int(max(px.width, px.height)), Int(min(px.width, px.height))]
            fields["refresh"] = UIScreen.main.maximumFramesPerSecond
        }
        if Thread.isMainThread { read() } else { DispatchQueue.main.sync(execute: read) }
        return fields
    }

    func serverControlUp() { decoder.reset() }

    func serverControlDown() {
        DispatchQueue.main.async {
            self.videoLayer.flushAndRemoveImage()  // 断开时清掉旧画面
            self.dot.isHidden = true
        }
    }

    /// 收到就画：坐标换算到视频实际显示区域（4:3 铺满时就是整个屏幕）
    func serverCursor(_ c: CursorMsg) {
        DispatchQueue.main.async {
            let r = AVMakeRect(aspectRatio: self.videoSize, insideRect: self.view.bounds)
            CATransaction.begin(); CATransaction.setDisableActions(true)
            self.dot.isHidden = !c.visible
            self.dot.position = CGPoint(x: r.minX + CGFloat(c.x) * r.width, y: r.minY + CGFloat(c.y) * r.height)
            CATransaction.commit()
        }
    }

    func serverMeasure(_ m: MeasureMsg) {}  // 亮度探测在下一个任务里接上

    func serverConfig(_ c: ConfigMsg) {
        decoder.configure(c)
        DispatchQueue.main.async {
            self.videoSize = CGSize(width: Int(c.width), height: Int(c.height))
            self.videoLayer.flushAndRemoveImage()  // 新世代：旧画面不可靠，等这一世代的完整帧
        }
    }

    func serverFrame(_ f: FrameMsg, tRecv: UInt64) { decoder.decode(f, tRecv: tRecv) }
}
```

- [ ] **Step 4: 自查（不编译也能查的）**

Run: `grep -n "import SwiftUI\|import Combine\|async let\|await \|Task {\|@available(iOS 1[3-9]" ios/Sources/*.swift ios/Core/Sources/USBScreenCore/*.swift`
Expected: 没有输出（没有用到 iOS 13 及以上的东西）。

Run: `grep -n "sendControl" ios/Sources/App.swift`
Expected: 每一处都在 `sendQueue.async { … }` 里面。

- [ ] **Step 5: 提交、推送、看 CI**

```bash
git add ios/Sources/Server.swift ios/Sources/VideoDecoder.swift ios/Sources/App.swift
git commit -m "iOS: protocol v2 transport - control and video connections, epochs, frame acks" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push origin HEAD:main
```

Run: `gh run list --workflow build-ios --limit 1`
然后: `gh run watch <运行号> --exit-status`
Expected: `core-tests` 和 `build` 都成功，`build` 产出 `USBSecondScreen-ipa`。

macOS 机器排队或被取消：`gh run rerun <运行号>`。
编译失败：`gh run view <运行号> --log-failed | grep -n "error:" | head -30` 看报错，只改报错指到的地方，保持「Produces」里的名字、签名和上面列的行为不变；改完再提交、推送，直到绿。报告里列出每一处改动和原因。

本任务不上机。上机在任务 13。

---

### Task 11: iPad 生命周期、显示节奏统计、亮度探测

**Files:**
- Modify: `ios/Sources/App.swift`（整个文件替换）

**Interfaces:**
- Consumes:
  - 任务 9：`Wire.pause(reason:)`、`Wire.resume()`、`Wire.ack(...)`、`Wire.luma(...)`、`Wire.keyframe(...)`、`Wire.stats(_:)`、`PacingStats`（`tick(newFrames:)`、`frameArrived(at:)`、`cursorDelay(ms:)`、`inflight(_:)`、`take()`）、`CursorMsg`、`MeasureMsg`、`ConfigMsg`、`FrameMsg`。
  - 任务 10：`Server`（`sendControl`、`hasControl`、`hasVideo`、`clockOffsetUs`）、`ServerDelegate`、`VideoDecoder`（`Output`、`Stats`、`onFrame`、`onNeedKeyframe`、`probeLuma`、`configure`、`decode`、`reset`、`invalidate`、`checkStall(active:)`、`takeStats()`）、`nowUs()`。
- Produces: `App.swift` 的最终版。对外行为：
  - 即将失去前台（`applicationWillResignActive`）：申请一小段后台时间，在控制连接上发「暂停」（reason 固定填 1），丢弃解码会话，清掉显示里的画面。
  - 回到前台（`applicationDidBecomeActive`）：控制连接还在就发「恢复」；握手字段里带 `active_ms`（回到前台已多少毫秒），供电脑端在「连接已断、靠重连恢复」时算总时间。
  - 已连上但这一轮的第一帧还没到：背景黑、光标可动、左下角小字「恢复中」；第一帧显示后去掉。暂停期间到的帧不显示，回报里 `t_present` 填 0。
  - 每秒统计多出：`ticks0 ticks1 ticks2p gap_max arrive_ms_p50 arrive_ms_p95 arrive_ms_max inflight_max cursor_ms_p50 cursor_ms_p95 cursor_ms_max thermal`。
  - 收到测量指令模式 1：每解一帧读画面中心 16×16 的亮度均值，跨过中点（128）的那一帧发测量结果。模式 0 关。
  - 每秒检查一次：没暂停、画面连接在、连续 2 秒没有任何帧解码成功，就发一次「要完整帧」（reason 3）。

- [ ] **Step 1: 写 `App.swift`（最终版）**

`ios/Sources/App.swift` 整个文件替换为：

```swift
import UIKit
import AVFoundation

@UIApplicationMain
final class AppDelegate: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private let root = ViewController()

    func application(_ application: UIApplication, didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        application.isIdleTimerDisabled = true
        window = UIWindow(frame: UIScreen.main.bounds)
        window?.rootViewController = root
        window?.makeKeyAndVisible()
        return true
    }

    func applicationWillResignActive(_ application: UIApplication) { root.pause(application) }
    func applicationDidBecomeActive(_ application: UIApplication) { root.resume() }
}

final class ViewController: UIViewController, ServerDelegate {
    private let server = Server()
    private let decoder = VideoDecoder()
    private let videoLayer = AVSampleBufferDisplayLayer()
    private let dot = CALayer()
    private let status = UILabel()      // 屏幕中间的连接状态
    private let recovering = UILabel()  // 角落的小提示：已连上，但这一轮的第一帧还没到
    private let sendQueue = DispatchQueue(label: "control.send")  // 所有发往电脑的消息都从这里发，主线程和解码线程不碰 socket

    // 以下只在主线程读写
    private var paused = false
    private var activeSince = CACurrentMediaTime()
    private var lastStats = CACurrentMediaTime()
    private var videoSize = CGSize(width: 1600, height: 1200)
    private var lumaHigh: Bool?               // 亮度探测：上一帧在中点之上还是之下

    private let statsLock = NSLock()          // 保护下面三个（解码线程和主线程都会碰）
    private var pacing = PacingStats()
    private var newFrames = 0
    private var pendingCursor: [UInt64] = []  // 上个刷新周期以来画过的光标消息的钩子时刻

    override var prefersStatusBarHidden: Bool { return true }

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
        recovering.textColor = UIColor(white: 1, alpha: 0.7)
        recovering.font = UIFont.systemFont(ofSize: 13)
        recovering.text = "恢复中"
        recovering.isHidden = true
        view.addSubview(recovering)
        decoder.onFrame = { [weak self] out in self?.decoded(out) }
        decoder.onNeedKeyframe = { [weak self] reason, code, epoch in
            guard let self = self else { return }
            self.sendQueue.async { self.server.sendControl(Wire.keyframe(reason: reason, code: code, epoch: epoch)) }
        }
        server.delegate = self
        server.start()
        let link = CADisplayLink(target: self, selector: #selector(tick(_:)))
        link.add(to: .main, forMode: .common)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        videoLayer.frame = view.bounds
        status.frame = CGRect(x: 0, y: view.bounds.midY - 20, width: view.bounds.width, height: 40)
        recovering.frame = CGRect(x: 12, y: view.bounds.maxY - 28, width: 120, height: 20)
    }

    // MARK: 生命周期（规格 5.3）

    /// 即将失去前台：先在控制连接上说「暂停」（申请一小段后台时间把它发完），再丢掉解码会话和旧画面。
    func pause(_ app: UIApplication) {
        guard !paused else { return }
        paused = true
        var task = UIBackgroundTaskIdentifier.invalid
        task = app.beginBackgroundTask { app.endBackgroundTask(task); task = .invalid }
        sendQueue.async { [server] in
            server.sendControl(Wire.pause(reason: 1))
            DispatchQueue.main.async { if task != .invalid { app.endBackgroundTask(task); task = .invalid } }
        }
        decoder.invalidate()
        videoLayer.flushAndRemoveImage()
        recovering.isHidden = !server.hasControl
    }

    /// 回到前台：控制连接还在就说「恢复」；不在就等电脑连进来（握手里带上回到前台多久了）。
    func resume() {
        guard paused else { return }
        paused = false
        activeSince = CACurrentMediaTime()
        lumaHigh = nil
        sendQueue.async { [server] in server.sendControl(Wire.resume()) }
    }

    // MARK: 每个刷新周期

    @objc private func tick(_ link: CADisplayLink) {
        statsLock.lock()
        let n = newFrames; newFrames = 0
        pacing.tick(newFrames: n)
        if !pendingCursor.isEmpty, let offset = server.clockOffsetUs {
            // 光标图层已改，最早在这个周期的目标时刻显示出来；换算到电脑时钟后减去钩子时刻
            let target = Int64(link.targetTimestamp * 1_000_000) + offset
            for t in pendingCursor { pacing.cursorDelay(ms: Double(target - Int64(t)) / 1000) }
        }
        pendingCursor.removeAll()
        statsLock.unlock()
        let now = link.timestamp
        guard now - lastStats >= 1 else { return }
        lastStats = now
        sendStats()
    }

    /// 每秒把解码和显示节奏统计发回电脑写日志（字段名见规格 9.6）
    private func sendStats() {
        decoder.checkStall(active: !paused && server.hasVideo)
        let s = decoder.takeStats()
        statsLock.lock()
        pacing.inflight(s.inflightMax)
        var fields = pacing.take()
        statsLock.unlock()
        fields["decode_fps"] = s.fps
        fields["decode_errors"] = s.errors
        fields["decode_ms_avg"] = (s.avgMs * 100).rounded() / 100
        fields["decode_ms_max"] = (s.maxMs * 100).rounded() / 100
        fields["dropped"] = s.dropped
        fields["last_error"] = s.lastError
        fields["thermal"] = ProcessInfo.processInfo.thermalState.rawValue
        sendQueue.async { [server] in server.sendControl(Wire.stats(fields)) }
    }

    // MARK: 解码输出（VideoToolbox 的线程）

    private func decoded(_ out: VideoDecoder.Output) {
        statsLock.lock()
        newFrames += 1
        pacing.frameArrived(at: CACurrentMediaTime())
        statsLock.unlock()
        var fmt: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: out.image, formatDescriptionOut: &fmt)
        var sample: CMSampleBuffer?
        if let f = fmt {
            var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: .invalid, decodeTimeStamp: .invalid)
            CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: out.image, formatDescription: f,
                                                     sampleTiming: &timing, sampleBufferOut: &sample)
        }
        if let sb = sample, let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: true), CFArrayGetCount(arr) > 0 {
            let dict = unsafeBitCast(CFArrayGetValueAtIndex(arr, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(dict, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                                 Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
        }
        let ready = sample
        DispatchQueue.main.async {
            var tPresent: UInt64 = 0  // 没显示的帧回报 0
            if let sb = ready, !self.paused {
                if self.videoLayer.status == .failed { self.videoLayer.flush() }
                self.videoLayer.enqueue(sb)
                tPresent = nowUs()
                self.recovering.isHidden = true
            }
            var messages = [Wire.ack(epoch: out.epoch, seq: out.seq, tRecv: out.tRecv, tDecoded: out.tDecoded, tPresent: tPresent)]
            if let luma = out.luma {
                let high = luma >= 128
                if let was = self.lumaHigh, was != high {  // 亮度跨过中点：这一帧就是含翻转的那帧
                    messages.append(Wire.luma(epoch: out.epoch, seq: out.seq, luma: luma, tRecv: out.tRecv,
                                              tDecoded: out.tDecoded, tPresent: tPresent))
                }
                self.lumaHigh = high
            }
            let toSend = messages
            self.sendQueue.async { [server = self.server] in toSend.forEach { server.sendControl($0) } }
        }
    }

    // MARK: ServerDelegate（网络线程）

    func serverStateChanged(_ text: String) {
        DispatchQueue.main.async { self.status.text = text; self.status.isHidden = text.isEmpty }
    }

    func serverHelloFields() -> [String: Any] {
        var sys = utsname()
        uname(&sys)
        let model = withUnsafeBytes(of: &sys.machine) { String(cString: $0.bindMemory(to: CChar.self).baseAddress!) }
        var fields: [String: Any] = ["model": model, "wifi_ip": "", "features": [String]()]
        fields["build"] = Bundle.main.object(forInfoDictionaryKey: "USBBuild") as? String ?? "dev"
        let read = {
            let px = UIScreen.main.nativeBounds.size
            fields["os"] = UIDevice.current.systemVersion
            fields["screen"] = [Int(max(px.width, px.height)), Int(min(px.width, px.height))]
            fields["refresh"] = UIScreen.main.maximumFramesPerSecond
            fields["active_ms"] = Int((CACurrentMediaTime() - self.activeSince) * 1000)
        }
        if Thread.isMainThread { read() } else { DispatchQueue.main.sync(execute: read) }
        return fields
    }

    func serverControlUp() {
        decoder.reset()
        decoder.probeLuma = false
        DispatchQueue.main.async { self.lumaHigh = nil; self.recovering.isHidden = false }
    }

    func serverControlDown() {
        decoder.probeLuma = false
        DispatchQueue.main.async {
            self.videoLayer.flushAndRemoveImage()  // 断开时清掉旧画面
            self.dot.isHidden = true
            self.recovering.isHidden = true
        }
    }

    /// 收到就画：坐标换算到视频实际显示区域（4:3 铺满时就是整个屏幕）
    func serverCursor(_ c: CursorMsg) {
        DispatchQueue.main.async {
            let r = AVMakeRect(aspectRatio: self.videoSize, insideRect: self.view.bounds)
            CATransaction.begin(); CATransaction.setDisableActions(true)
            self.dot.isHidden = !c.visible
            self.dot.position = CGPoint(x: r.minX + CGFloat(c.x) * r.width, y: r.minY + CGFloat(c.y) * r.height)
            CATransaction.commit()
            self.statsLock.lock(); self.pendingCursor.append(c.t); self.statsLock.unlock()
        }
    }

    func serverMeasure(_ m: MeasureMsg) {
        decoder.probeLuma = m.mode == 1  // 模式 2（回传一块）在里程碑 2 实现
        DispatchQueue.main.async { self.lumaHigh = nil }
    }

    func serverConfig(_ c: ConfigMsg) {
        decoder.configure(c)
        DispatchQueue.main.async {
            self.videoSize = CGSize(width: Int(c.width), height: Int(c.height))
            self.videoLayer.flushAndRemoveImage()  // 新世代：旧画面不可靠，等这一世代的完整帧
            self.recovering.isHidden = false
        }
    }

    func serverFrame(_ f: FrameMsg, tRecv: UInt64) { decoder.decode(f, tRecv: tRecv) }
}
```

和任务 10 的版本相比多了什么（审查时对着看）：`AppDelegate` 的两个生命周期回调；`pause(_:)` / `resume()`；`recovering` 提示；`statsLock` 保护的 `pacing`、`newFrames`、`pendingCursor`；`tick(_:)` 里每个刷新周期的计数和光标延迟；`sendStats()` 里的 `checkStall` 和新增字段；`decoded(_:)` 里的暂停判断和亮度跨越；`serverHelloFields()` 里的 `active_ms`；`serverMeasure(_:)`。

光标延迟的算法（规格 4.1 丙）：光标消息带电脑端钩子回调的时刻 `t`（电脑时钟）。主线程改完图层位置后把 `t` 记下；下一个刷新周期的回调里，用这个周期的目标显示时刻（`CADisplayLink.targetTimestamp`，iPad 时钟）加上对时偏移（电脑时钟 − iPad 时钟）换算到电脑时钟，减去 `t`，就是这条光标的带内延迟。还没对时的时候不记。

- [ ] **Step 2: 自查**

Run: `grep -n "applicationWillResignActive\|applicationDidBecomeActive\|beginBackgroundTask\|checkStall\|thermalState\|targetTimestamp\|active_ms" ios/Sources/App.swift`
Expected: 七个词都能找到。

Run: `grep -n "sendControl" ios/Sources/App.swift`
Expected: 每一处都在 `sendQueue.async { … }` 里面（主线程不直接发）。

- [ ] **Step 3: 提交、推送、看 CI**

```bash
git add ios/Sources/App.swift
git commit -m "iOS: pause/resume around backgrounding, display pacing and cursor latency stats, luma probe" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push origin HEAD:main
```

Run: `gh run list --workflow build-ios --limit 1`
然后: `gh run watch <运行号> --exit-status`
Expected: `core-tests` 和 `build` 都成功。

macOS 机器排队或被取消：`gh run rerun <运行号>`。编译失败：`gh run view <运行号> --log-failed | grep -n "error:" | head -30`，只改报错指到的地方，保持上面「对外行为」不变，改完再推，直到绿；报告里列出每一处改动。

---

### Task 12: CI——安装包带构建号，核对产物

**Files:**
- Modify: `ios/project.yml`
- Modify: `.github/workflows/build-ios.yml`

**Interfaces:**
- Consumes: 任务 10、11 的 `App.swift` 里读构建号的写法：`Bundle.main.object(forInfoDictionaryKey: "USBBuild") as? String ?? "dev"`；任务 9 改过的工作流（已有 `core-tests` 任务和 `shared/**` 触发路径）。
- Produces: 安装包的 `Info.plist` 里有 `USBBuild` = 编译时的 git 短哈希；iPad 握手里的 `build` 就是它，电脑日志的「握手完成」一行能看到，验收时用来确认 iPad 上装的是哪一版。

- [ ] **Step 1: 改 `ios/project.yml`**

整个文件替换为（比现在多两行：`USBBuild: $(USB_BUILD)` 和 `USB_BUILD: dev`；`sources` 那行是任务 9 改好的）：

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
    sources: [Sources, Core/Sources/USBScreenCore]
    info:
      path: Sources/Info.plist
      properties:
        CFBundleDisplayName: USB副屏
        UIRequiresFullScreen: true
        UIStatusBarHidden: true
        UIViewControllerBasedStatusBarAppearance: false
        UISupportedInterfaceOrientations~ipad: [UIInterfaceOrientationLandscapeLeft, UIInterfaceOrientationLandscapeRight]
        UISupportedInterfaceOrientations: [UIInterfaceOrientationLandscapeLeft, UIInterfaceOrientationLandscapeRight]
        USBBuild: $(USB_BUILD)
    settings:
      base:
        TARGETED_DEVICE_FAMILY: "2"
        SWIFT_VERSION: "5.0"
        PRODUCT_BUNDLE_IDENTIFIER: io.github.usbsecondscreen.app
        CODE_SIGNING_ALLOWED: "NO"
        CODE_SIGNING_REQUIRED: "NO"
        ENABLE_BITCODE: "NO"
        USB_BUILD: dev
```

- [ ] **Step 2: 改 `.github/workflows/build-ios.yml`**

整个文件替换为（比任务 9 之后多了：`xcodebuild` 带 `USB_BUILD="$(git rev-parse --short HEAD)"`；打包后多打印一项 `USBBuild`）：

```yaml
name: build-ios
on:
  push:
    paths: ["ios/**", "shared/**", ".github/workflows/build-ios.yml"]
  workflow_dispatch:
jobs:
  core-tests:
    runs-on: macos-15
    steps:
      - uses: actions/checkout@v4
      - name: Select Xcode
        run: sudo xcode-select -s /Applications/Xcode_16.4.app && swift --version
      - name: Core unit tests (no device, no simulator)
        run: cd ios/Core && swift test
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
            ARCHS=arm64 CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO CODE_SIGN_IDENTITY="" \
            USB_BUILD="$(git rev-parse --short HEAD)" build
      - name: Package IPA
        run: |
          cd ios && mkdir Payload
          cp -R build/Build/Products/Release-iphoneos/USBSecondScreen.app Payload/
          zip -qr USBSecondScreen.ipa Payload
          plutil -p Payload/USBSecondScreen.app/Info.plist | grep -E 'MinimumOSVersion|CFBundleIdentifier|USBBuild'
      - uses: actions/upload-artifact@v4
        with:
          name: USBSecondScreen-ipa
          path: ios/USBSecondScreen.ipa
```

- [ ] **Step 3: 提交、推送、看 CI**

```bash
git add ios/project.yml .github/workflows/build-ios.yml
git commit -m "CI: stamp the build id into the app and print it after packaging" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push origin HEAD:main
```

Run: `gh run list --workflow build-ios --limit 1`
然后: `gh run watch <运行号> --exit-status`
Expected: 两个任务都成功。

Run: `gh run view <运行号> --log | grep -E "MinimumOSVersion|CFBundleIdentifier|USBBuild"`
Expected: 三行：`"MinimumOSVersion" => "12.0"`、`"CFBundleIdentifier" => "io.github.usbsecondscreen.app"`、`"USBBuild" => "<7 位短哈希>"`，短哈希等于 `git rev-parse --short HEAD` 的输出。`USBBuild` 是 `dev` 或空：说明构建设置没传进去，检查 `xcodebuild` 那几行的续行符 `\`。

macOS 机器排队或被取消：`gh run rerun <运行号>`。

---

### Task 13: 上机验收【主控 + 使用者】

这一任务不派给实施者。主控负责装包、跑程序、读日志、写记录；使用者负责操作 iPad，全程约 1 小时（其中 30 分钟是正常使用，不用盯着）。

**Files:**
- Create: `docs/notes/step2-m1-acceptance.md`

**Interfaces:**
- Consumes: 任务 1～12 的全部产出；`docs/notes/step2-baseline.md`（里程碑 0）；`docs/notes/step2-measure-procedures.md`。
- Produces: 验收记录；通过后才开始里程碑 2。

- [ ] **Step 1: 【主控】装包**

征得使用者同意后，停掉正在跑的旧版 `python -m usbscreen run`（Ctrl+C）。

下载任务 12 那次运行的产物：`gh run download <运行号> -n USBSecondScreen-ipa -D .superpowers/ipa`
查设备号：在 `pc` 目录运行 `python -c "from usbscreen import usbmux; print(usbmux.list_devices())"`，取 `conn` 是 `USB` 那一项的 `id`。
安装：`plumesign.exe sign -p .superpowers\ipa\USBSecondScreen.ipa --apple-id --register-and-install --udid <上一步的 id>`
Expected: `Installation complete!`。iPad 上「设置 → 通用 → 设备管理」里仍是已信任。

- [ ] **Step 2: 【主控 + 使用者】连通与握手**

Run（Windows 命令提示符，`pc` 目录）: `python -m usbscreen run --ffmpeg ..\bin\ffmpeg.exe > ..\run-m1.log`，iPad 上打开「USB副屏」。
Expected（看 `run-m1.log`）: 依次出现 `iPad 已接入（USB，设备号 …）`、`握手完成，会话 …，iPad：{… 'build': '<任务 12 的短哈希>' …}`、`世代 1：60 帧，启动到首帧 … ms`、`连接：光标确认 … ms`、`连接：首帧显示 … ms`；之后每秒一行 `iPad {…}`（含 `ticks1`、`gap_max`、`thermal`）和一行 `PC {…}`（含 `rtt_ms`、`unacked`）。iPad 出画面，圆点跟手。

握手里的 `build` 不是任务 12 的短哈希：iPad 上不是刚装的包，回到第 1 步。
出现 `iPad 上的 App 版本过旧`：同上。

- [ ] **Step 3: 【主控 + 使用者】切回前台 5 次、锁屏解锁 5 次**

使用者一只手一直小幅晃动鼠标（光标停在副屏上）。每次：按主屏幕键回桌面，等 5 秒，点开 App，等画面稳定 5 秒。做 5 次。再锁屏 5 秒、解锁，做 5 次。使用者留意回来的瞬间有没有花屏（画面撕裂、色块）。

Run（WSL，仓库根目录）: `grep -n -E "iPad 暂停|iPad 恢复|恢复：|连接（|连接：|会话结束：" run-m1.log | tail -80`
读法：
- 控制连接还在的那几次：`iPad 恢复` 后面跟 `恢复：光标确认 A ms` 和 `恢复：首帧显示 B ms`。鼠标 = A，画面 = B。
- 控制连接已断的那几次：出现 `会话结束：…`，随后 `连接（iPad 回到前台已 N ms）：光标确认 A ms` 和 `…：首帧显示 B ms`。这里 N 是握手那一刻 iPad 报的数，A、B 从握手完成起算，所以鼠标 = N + A，画面 = N + B。

Expected: 10 次里每次鼠标 ≤ 200 ms、画面 ≤ 700 ms；使用者没看到花屏；这段时间 `iPad {…}` 行里的 `decode_errors` 都是 0。
把 10 组数字和每次走的是哪条路记下来。

- [ ] **Step 4: 【主控 + 使用者】拔线重插 5 次**

每次：拔线，等 5 秒，插回，等画面稳定 5 秒。

Run: `grep -n -E "等待 iPad 接入|iPad 已接入|首帧显示" run-m1.log | tail -30`
读法：每次重插对应一行 `iPad 已接入（…）` 和它后面第一行 `…首帧显示 …`，两行开头的时间戳（带毫秒）相减。
Expected: 5 次都 ≤ 3 秒，没有花屏。

- [ ] **Step 5: 【主控 + 使用者】30 分钟正常使用，含一段满载**

停掉主程序再启动一次，日志换一个文件：`python -m usbscreen run --ffmpeg ..\bin\ffmpeg.exe > ..\run-m1-30min.log`
前 10 分钟照 `docs/notes/step2-measure-procedures.md` 第 1 节的标准场景做（最后 2 分钟全屏放视频，这就是满载）；后 20 分钟使用者照常用副屏。期间不切后台、不拔线。主控记 3 次任务管理器里 `ffmpeg.exe` 和 `python.exe` 的 CPU。

Run（做完后，`pc` 目录）: `python -m usbscreen summarize ..\run-m1-30min.log`
Expected:
- 「解码错误合计」0
- 「重新对齐次数」0，「iPad 要完整帧次数」0
- 「心跳往返 ms 99%」≤ 5（样本数约 1800）
- 「恰好一帧新画面的刷新周期占比」「出现 ≥3 个周期没有新帧的秒数」「编码输出→提交显示 ms」「光标带内延迟 ms」有数字（第一份，不设目标）
- 「钩子回调自身耗时 µs 99%」（`hook_cb_us`）≤ 2000；「每帧字节 最大」和基线对比：每帧字节最大值应该明显变小（没有周期关键帧了）

任何一条不满足，先别下结论，按第 7 步查。

- [ ] **Step 6: 【主控 + 使用者】带内视频延迟**

停掉主程序。Run（`pc` 目录）: `python -m usbscreen measure latency --ffmpeg ..\bin\ffmpeg.exe --flips 200 > ..\run-m1-latency.log`
副屏会全屏黑白闪约 2 分钟，iPad 上跟着闪；做完自动退出。
Expected: `run-m1-latency.log` 末尾是报告：`带内视频延迟：200 次翻转`，五段各有中位、95%、99%，最后一行 `翻转后第一个大帧与 iPad 报的帧一致：K/200`。
K 明显小于 200（比如不到 180）：说明「大帧」判定和 iPad 的亮度判定常常差一帧，把现象记进验收记录第 2 节，数字仍以 iPad 报的帧为准。
一次都配不上（0 次翻转、程序不退出）：按 Esc 退出，看日志里有没有 `握手完成`、`PC {…}` 行里有没有 `rtt_ms`（没有就是没对上时），记下现象回到任务 7 / 11 查。

做完重新启动 `python -m usbscreen run …`，让使用者继续用。

- [ ] **Step 7: 【主控】成片解码错误的根因**

先确认结构性原因（不依赖复现）：读第 1 步的日志和旧代码，确认「成片」是一次初始错误之后一直错到下一个周期关键帧（旧版 App 那时不要完整帧，10 秒才有一个关键帧）。把依据写进记录第 5 节第一条。

再看这次有没有初始错误：
Run: `grep -n -E "iPad 要完整帧|出错前的码流|重新对齐" run-m1.log run-m1-30min.log`
- 没有输出：记「未复现」。让使用者之后照常用，日志一直重定向到文件；每天看一次这条 `grep`，连续用满 8 小时没有再出现，就在记录里写明时长。逐步刷新不启用。
- 有输出：记下 reason、code、世代、帧序号。然后带 `--record` 重跑到再次出现（`python -m usbscreen run --ffmpeg ..\bin\ffmpeg.exe --record > ..\run-m1-record.log`，磁盘上 `pc\decode-dumps\epoch-current.h264` 会按约 1.9 MB/秒增长，每个世代覆盖一次；盯着磁盘空间）。出现后在 `pc\decode-dumps` 里找最新的 `decode-error-…-full.h264`：
  Run: `..\bin\ffmpeg.exe -v error -i decode-dumps\<文件名>-full.h264 -f null -`
  没有任何输出：电脑发出的码流是好的，问题在 iPad 侧（把错误码、当时的 `inflight_max`、`thermal`、是否刚切过前台记下来）。
  有报错：电脑端产出或切分有问题，把报错原样记下，对照同名 `.json` 里出错帧附近的字节数。
  结论和下一步（修哪里、要不要启用逐步刷新做安全网）写进记录第 5 节，向使用者汇报后再定。

- [ ] **Step 8: 【主控】写验收记录**

`docs/notes/step2-m1-acceptance.md`，按下面的模板填（`__` 都要填成实测数字或结论；测不了的写「未测」和原因）：

```markdown
# 第 2 步里程碑 1「生命周期与背压」验收记录

日期：（实测当天填）
被测版本：电脑端和 iPad App 的构建号（握手日志里的 `build`）：__ / __
设备：iPad Air 1（iOS 12.5.7），USB；Windows 11 笔记本，虚拟屏 1600×1200、缩放 150%。
测法：`docs/notes/step2-measure-procedures.md` 加本文各节写明的日志读法。日志不进仓库。

## 1. 验收表

| 项目 | 标准（设计文档第 12 节） | 实测 | 结论 |
|---|---|---|---|
| 切回前台 5 次：鼠标可动 | 每次 ≤ 200 ms | __ __ __ __ __ ms | |
| 切回前台 5 次：画面 | 每次 ≤ 700 ms | __ __ __ __ __ ms | |
| 切回前台：花屏帧 | 无 | 使用者目视：__；期间 `decode_errors` 合计 __ | |
| 锁屏解锁 5 次：鼠标 / 画面 | 同上（记录用） | __ / __ … | |
| 拔线重插 5 次：恢复 | 每次 ≤ 3 秒 | __ __ __ __ __ 秒 | |
| 满载时心跳往返 | 99% ≤ 5 ms | 99% __ ms（__ 个样本），最大 __ ms | |
| 30 分钟：解码错误 | 0 | __ | |
| 30 分钟：重新对齐 | 0 次 | __ | |
| 带内视频延迟（第一份数字，不设目标） | — | 中位 __ ms，95% __ ms，99% __ ms（__ 次翻转） | — |
| 显示节奏（第一份数字，不设目标） | — | 恰好一帧的周期占比 __；≥3 个周期无新帧的秒数 __ | — |

每次「切回前台」走的是哪条路（控制连接还在，日志是 `恢复：…`；还是连接已断，日志是 `连接（iPad 回到前台已 N ms）：…`）：__

## 2. 带内延迟分段（`measure latency --flips 200` 的输出原样贴）

（贴输出）

## 3. 30 分钟汇总（`summarize` 的输出原样贴）

（贴输出）

## 4. 和基线对比

| 指标 | 基线（里程碑 0） | 本次 | 说明 |
|---|---|---|---|
| 解码帧率中位 | | | |
| 每帧解码耗时中位 / 最长 | | | |
| 含 >20 ms 慢帧的秒数（每 10 分钟） | | | |
| 每帧字节数 最大 | | | 去掉了周期关键帧 |
| 钩子回调自身耗时 µs 99%（hook_cb_us，目标 ≤ 2000） | | | |
| 电脑端占用 | | | |
| 切回前台：鼠标 | | | |

任何一项退步都要写原因。

## 5. 成片解码错误的根因

- 第 1 步两次成片错误的结构：__（一次初始错误之后，后面的帧全部依赖它，旧版 App 不要完整帧，所以一直错到下一个周期关键帧——这一条由第 1 步的日志和代码确认 / 否定）
- 本次是否复现了初始错误：__（没有 / 有 __ 次）
- 复现时的证据：错误码 __；出错的世代和帧序号 __；留存的码流用 `ffmpeg -v error -i <文件>-full.h264 -f null -` 在电脑上解码的结果 __（无报错说明码流本身是好的，问题在 iPad 侧；有报错说明电脑端产出或切分有问题）
- 结论：__
- 没有复现时：写「30 分钟加日常使用 __ 小时未复现」，保留留存码流的机制，逐步刷新不启用。

## 6. 未核实事项的结论（设计文档第 14 节）

- 第 4 项（−12903 与后台回收解码会话）：进后台前主动丢弃会话后，回前台是否还见到 −12903：__
- 第 9 项（两条连接在 USB 上是否互相拖累）：见上表「满载时心跳往返」。

## 7. 使用者反馈

（原话）
```

自查：
Run: `grep -n "__" docs/notes/step2-m1-acceptance.md`
Expected: 没有输出。
逐项核对：记录里的每个数字都能在 `summarize` 输出、`measure latency` 报告或上面几条 `grep` 的输出里找到原样。

Run: `git status --short`
Expected: 只有 `docs/notes/step2-m1-acceptance.md`；日志、`decode-dumps/`、`.superpowers/` 都没有被加进来。

- [ ] **Step 9: 【主控】提交**

```bash
git add docs/notes/step2-m1-acceptance.md
git commit -m "Step 2 milestone 1: acceptance results" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push origin HEAD:main
```

验收标准（规格第 12 节里程碑 1，逐条对记录第 1 节的表）：切回前台 5 次鼠标 ≤ 200 ms、画面 ≤ 700 ms、无花屏帧；拔插 5 次每次 ≤ 3 秒；满载时控制连接心跳往返 99% ≤ 5 ms；30 分钟解码错误 0、重新对齐 0 次；带内延迟和节奏有了第一份数字。有一条不达标就不算通过：把数字和现象告诉使用者，一起定是修还是调整标准。

---

## 读规格时定下的几处（规格没写死，本计划这样定）

| 规格里的说法 | 本计划的定法 | 理由 |
|---|---|---|
| 9.4 画面配置里有色彩矩阵和范围 | 本里程碑两个字段都填 0（未指定），iPad 不看 | 色彩对齐是里程碑 2 的事；现在 ffmpeg 转色没有写标记，填 1 会是假话 |
| 9.3「再见」的 reason 只举了例子 | 1 版本不符、2 被新会话顶掉、3 会话号对不上、4 正常退出 | 两端要有同一张表 |
| 5.3 暂停原因分「进后台 / 锁屏」 | iPad 一律填 1 | iOS 12 在 `applicationWillResignActive` 时分不出是按了主屏幕键还是锁屏；这个字段只进日志 |
| 5.5「双方各发一条握手」 | 电脑连上立刻发；iPad 读到电脑的握手后回（要照抄 `role`） | 效果相同；iPad 不读就不知道这条连接是什么用途 |
| 5.5 心跳超时 3 秒 | 暂停期间电脑不判超时 | App 挂起后不会回消息；判了会断掉本该保持的控制连接，恢复就要走重连 |
| 5.2「待发槽里上一帧还没发完下一帧又来了」 | 发送线程正卡在写不进去的连接上、编码器又出了新帧，算一次 | 只看「槽非空」会把线程调度的抖动算进去，30 分钟里凑够 3 次就会误触发重新对齐 |
| 5.2「在解码中的帧数持续 ≥ 3」 | 最近 3 条每秒统计的 `inflight_max` 都 ≥ 3 | 给「持续」一个可测的定义 |
| 4.4「第一条光标被确认」 | 光标后面紧跟一条心跳请求，它的应答回来即算确认 | 协议里光标没有逐条确认；控制连接按序，这个应答能证明光标已被处理 |
| 4.4 起点是「iPad 说我回来了」 | 连接没断：从收到「恢复」起算。连接断了：握手里加可选字段 `active_ms`，验收时加回去 | 否则重连那条路的时间会被少算 |
| 4.1 甲 用「翻转后第一个大帧」定位含翻转的帧 | 以 iPad 报的帧序号为准，「大帧」只做交叉检查并报一致率 | iPad 直接看到了像素，比按字节数猜可靠；两者不一致本身是有用的信息 |
| 4.1 甲 子命令 `usbscreen measure latency` | 它自己连 iPad、自己推流，不依附正在跑的 `run` | 翻转时刻和帧时刻要在同一个进程的同一个时钟上 |
| 9.2 握手里的 `build` 是 git 短哈希 | iPad 端由 CI 写入；电脑端取环境变量 `USBSCREEN_BUILD`，没设是 `dev` | 电脑端从 Windows 运行，不保证有 git 可调 |
| 10「存出错前 2 秒的码流」 | 写盘内容 = 本世代第一帧 + 最近 2 秒；另有 `--record` 把整个世代写盘 | 没有周期关键帧后，只有 2 秒的 P 帧无法单独解码验证 |
| 任务顺序「iOS 之后再做 CI」 | `swift test` 的 CI 任务随任务 9 一起加；任务 12 只做构建号和产物核对 | 本机没有 Swift，任务 9 的测试只能在 CI 上跑，不带上它任务 9 就没法验收 |

本里程碑不做、已有去处的：光标形状（类型 6、7，里程碑 4）；测量指令模式 2「回传一块」和色彩对齐（里程碑 2）；FLV 封装、编码器直接吃 BGRA、Metal 显示路径、`sys.setswitchinterval`、钩子失效时改轮询（里程碑 3）；图块连接（里程碑 7）；`wifi_ip`（第 3 步，现在填空串）；运行中显示器布局变化后重新找虚拟屏（第 4 步；本里程碑只做「启动时找不到就每 10 秒重试」）。

## 自查记录

**规格覆盖（里程碑 1 的内容逐项对任务）：**

| 规格要求 | 任务 |
|---|---|
| 9.1 通用规则：消息格式、4 MB 上限、未知类型跳过、微秒时刻 | 1（编码、上限）、5（跳过）、9、10 |
| 5.1 / 9.2 双连接、握手、会话号配对、新会话顶掉旧会话 | 5、6（电脑）；9、10（iPad） |
| 5.5 握手等 1 秒、旧版 App 提示每分钟一次、版本不一致两边提示且不建画面连接 | 5、6、8；10 |
| 5.5 心跳请求与应答分开、每秒一次、3 秒超时 | 1、5；9、10 |
| 4.1 甲 心跳对时（最近 10 次取往返最短） | 2、5；9、10 |
| 9.4 画面配置、帧序号、世代号、每世代第一帧是完整帧 | 1、4（拆 NAL、取参数集）、6；9、10 |
| 5.2 / 9.3 帧回报（三个时刻） | 1、6；10 |
| 5.2 未确认帧数、发送缓冲 128 KB、非阻塞写、待发槽、三种触发、重新对齐 | 2、6 |
| 5.2 持续跟不上降到 30 帧、5 分钟后升回；第 10 节发热降帧率 | 2、6；11（`thermal`） |
| 5.3 暂停与恢复、恢复期间黑底加「恢复中」、不显示出错的帧 | 6；11 |
| 5.3 / 8.1 主动重建解码会话（进后台丢弃、新世代重建） | 10、11 |
| 5.4 快速重连的间隔、订阅设备事件、断了退回 500 ms 轮询、状态变化才记日志 | 2、3、8 |
| 6.3 去掉周期关键帧；需要完整帧时重启编码器配合世代号 | 4（含实机探测）、6 |
| 6.3 安全网：2 秒无帧主动要完整帧 | 10（`checkStall`）、11（每秒调用） |
| 6.3 / 第 10 节 查清成片解码错误的根因：错误码、留存码流 | 4（`StreamTap`）、6（日志和写盘）、10（带错误码的请求）、13（第 7 步） |
| 4.1 甲 带内视频延迟探测（翻转窗口、亮度探测、四段、分位数） | 1、7、8；10（`centerLuma`）、11 |
| 4.1 丙 光标带内延迟（光标带钩子时刻、iPad 报分位数）、钩子回调延迟 | 5、6（`hook_ms`）；9、11 |
| 4.2 / 9.6 显示节奏统计字段 | 9、11；7（汇总） |
| 9.6 另加一个子命令把日志汇总成表 | 7（`summarize` 扩展） |
| 第 10 节 ffmpeg 自己退出：记返回码和错误输出、1 秒最多重启 1 次、连续 5 次后每 10 秒 | 6 |
| 第 10 节 画面连接断而控制连接还在 → 重新对齐；控制连接断 → 全部收尾 | 6；10 |
| 第 10 节 统计、帧回报内容不合法 → 记日志后忽略 | 5（`_dispatch`）、6（`on_stats`） |
| 8.1 遗留小问题：解码错误不重复计数、断开清旧帧、连续接受失败重建监听 | 10 |
| 第 11 节 协议样例文件两端共用；纯 Swift 逻辑用 `swift test` | 1、9 |
| 第 11 节 会话状态机测试：握手超时、版本不符、暂停恢复、重新对齐触发、世代递增、降帧率滞回、控制连接断开全部收尾、不残留编码器进程 | 2、5、6（每个测试收尾时断言所有画面源都已关闭） |
| 第 12 节验收数字 | 13 |
| 第 14 节第 4、9 项（−12903、两条连接是否互相拖累） | 13（记录第 6 节） |

**占位符检查：** 任务步骤里没有「待定」「以后补」「类似任务 N」；验收记录模板里的 `__` 是任务 13 的填写位置，第 8 步用 `grep` 确认填完。任务 4 的 `GOP` 取值由第 1 步的实机探测决定，给了默认值、候选顺序和都不行时的处理。

**名字和类型一致性（跨任务核对过的）：**
- `protocol.pack/unpack` 的字段顺序和 `shared/protocol-v2-vectors.json`、Swift 的 `Wire.*` 一致（样例文件是从电脑端实现生成的，Swift 测试读同一份）。
- `control.handshake` 返回三元组 `(hello, reader, pending)`，任务 6 的两处调用都按三元组用（画面连接那处不取返回值）。
- `ControlChannel` 的 `handlers`、`on_second`、`stats`、`paused`、`ping(on_pong=)`、`skip_rtt_before_next_ping()`、`resend_cursor()` 在任务 5 定义、任务 6 使用，写法一致。
- `probe` 的三个成员 `on_frame(seq, t_out, size)`、`on_result(seq, luma, t_recv, t_decoded, t_present, offset_us)`、`done` 在任务 6（调用方）和任务 7（实现）一致；任务 8 的假 `probe` 只在 `run_session` 被替换掉的测试里出现。
- `run_session` 的返回值四种，任务 8 的 `supervise` 每种都有分支。
- 日志写法：任务 6 写的 `重新对齐（第 N 次）`、`恢复：…`、`连接…：…`、`iPad 要完整帧：`、`会话结束：` 与任务 7 汇总里的正则、任务 13 的 `grep` 一致。
- iPad 统计的键名（`ticks0 ticks1 ticks2p gap_max inflight_max cursor_ms_p50 cursor_ms_p95 thermal`）在任务 9 / 11（产生）、任务 6（`inflight_max`、`thermal` 给降帧率）、任务 7（汇总）一致。
- Swift：`ServerDelegate` 的八个方法在任务 10 的 `Server.swift`（调用）和两版 `App.swift`（实现）一致；`VideoDecoder.Output` / `Stats` 的字段名在 `VideoDecoder.swift` 和 `App.swift` 一致。

**代码验证：**
- 任务 1～8 的 Python 代码已在临时目录里按任务顺序一批批套到里程碑 0 之后的代码上，每批后跑全量测试：WSL（Python 3.12）依次是 64、81、86、98、113、118、127、132 个测试，都通过（另有 6 个仅 Windows 的跳过）；最终状态在 Windows（Python 3.14）上 132 个全部通过，连跑 3 遍没有偶发失败。
- 任务 9～11 的 Swift 代码没有在本机编译过（本机没有 Swift）。它们的验证是 CI：任务 9 的 `swift test`，任务 10、11 的 `xcodebuild`。实施者要预期有少量编译错误需要按报错修正，这在各任务的最后一步里写了怎么处理。
- 没有实测过的事实假设：`-g 1000000` 能否让 `h264_amf` 不发周期关键帧（任务 4 第 1 步实测）；App 挂起后控制连接能保持多久（任务 13 第 3 步记录每次走的是哪条路）；两条连接在 USB 上是否互相拖累（任务 13 第 5 步的心跳往返）。

## 任务之间共用的文件和接口（派发前先看）

| 文件 / 接口 | 谁产出 | 谁使用 | 注意 |
|---|---|---|---|
| `shared/protocol-v2-vectors.json` | 1 | 1 的测试、9 的 Swift 测试 | 改它要两边测试一起跑；CI 已对 `shared/**` 触发 |
| `pc/usbscreen/protocol.py` | 1（重写，留着 `cursor_payload`） | 5、6、7（测试）、8 | 6 删 `cursor_payload`；1 到 6 之间旧 `session.py` 靠它活着 |
| `pc/usbscreen/clock.py`、`backpressure.py` | 2 | 5（`ClockSync`、`now_us`）、6（`Backpressure`、`FpsPolicy`）、8（`retry_delay`、`Throttle`、`now_us`） | — |
| `pc/usbscreen/usbmux.py` | 3 | 8（`DeviceWatcher`、`connect`） | 现有 `list_devices`、`connect` 的签名不变 |
| `pc/usbscreen/video.py` | 4 | 6（`split_frame`、`StreamTap`、`VideoSource`）、8（`ffmpeg_cmd(fps=)`、`find_output`、`StreamTap`） | `GOP` 的值取决于 4 的第 1 步（主控） |
| `pc/usbscreen/control.py` | 5 | 6 | — |
| `pc/usbscreen/session.py`、`pc/tests/test_session.py` | 6（重写） | 7（往测试里加 `ProbeTest`）、8（`run_session`） | 6 做完到 8 做完之间 `python -m usbscreen run` 不能用（旧 `__main__` 还在调 `run_once`） |
| `probe` 的调用约定 | 6 定（调用方） | 7 实现 `LatencyProbe` | 6 的测试不依赖 `probe.py`；7 才加 `ProbeTest` |
| `pc/usbscreen/measure.py`、`test_measure.py` | 里程碑 0 建，7 整个替换 | 5、6（`SecondStats`）、7、8、13 | 7 之前的任务只用 `SecondStats` 和 `percentile` |
| `pc/usbscreen/measure_ui.py` | 里程碑 0 建，7 追加 `run_flips` | 8 | — |
| `pc/usbscreen/__main__.py` | 里程碑 0 的版本，8 整个替换 | 13 | 日志时间戳从 8 起带毫秒；7 的汇总两种都认 |
| 日志里的固定写法 | 6、8 | 7（汇总）、13（`grep`） | 改写法要三处一起改 |
| `ios/Core/Sources/USBScreenCore/*.swift` | 9 | 10、11 | 9 里因编译错误做的改名要同步到 10、11 的任务文本再派发 |
| `ios/Sources/Server.swift`、`VideoDecoder.swift` | 10 | 11 | 同上：10 里因编译错误改了签名，派发 11 前把改动告诉实施者 |
| `ios/Sources/App.swift` | 10（传输版），11（最终版，整个替换） | 13 | 两个任务都整个替换，不能并行 |
| `ios/project.yml`、`.github/workflows/build-ios.yml` | 9（加源码目录、`core-tests`、触发路径），12（构建号，整个替换） | 13 | 12 的整个替换以 9 之后的文件为底 |
| 协议行为（握手顺序、世代、帧回报、暂停恢复） | 电脑端 5、6；iPad 端 10、11 | 13 才第一次真机对接 | 两端只靠样例文件和本计划的「协议第 2 版速查」对齐；13 第 2 步连不通先查握手日志 |

顺序：1 → 2 → 3 → 4 → 5 → 6 → 7 → 8（电脑端），9 → 10 → 11 → 12（iPad 端和 CI），最后 13。任务 2、3 不依赖任务 1，可以和它并行；任务 9 只依赖任务 1 的样例文件，可以和任务 2～8 并行；其余按顺序逐个做。使用者在任务 13 之前继续用里程碑 0 结束时的电脑端和 iPad 上的旧 App（新旧两端不能混用）。
