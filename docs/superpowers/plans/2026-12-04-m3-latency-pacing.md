# 第 2 步里程碑 3「延迟与节奏」实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把带内视频延迟压到中位 ≤ 50 ms、95% ≤ 70 ms，把「每个刷新周期恰好一帧」做到 ≥ 99%、≥ 50 ms 的卡顿 10 分钟 ≤ 1 次，钩子回调 99% 保持 ≤ 2 ms。每项改动都留前后对比数字；达不到的，写清差距落在哪一段。

**Architecture:** 四处动手，每处都做成可切换、先量后定。① 截屏到编码不出显存：ddagrab 的显卡帧经 `vpp_amf` 转色后直接给 `h264_amf`，并关掉 ffmpeg 的固定帧率补帧（现在的「60 帧」有一半是补出来的重复帧，帧成对到达的根源在这里）。② ffmpeg 的输出换成每帧带长度的 FLV，电脑端读够就发，不再等下一帧的开头；发给 iPad 的内容不变。③ iPad 的显示方式由电脑在握手里指定（系统视频图层立即显示 / 按刷新节拍 / 带显示时刻、直接设图层内容、Metal 自己画，各配排 1 帧或 2 帧），上机比过再定默认；其中带内比得出高下的只有「立即 / 排 1 帧 / 排 2 帧」，几条上屏路径之间的先后要等里程碑 5 的相机。④ 补三处打点：心跳往返拆成上行和下行、iPad 发心跳应答的耗时、iPad 主线程每个刷新周期的耗时；帧回报里的「提交显示」改报目标显示时刻（规格 4.1 甲的定义）。电脑端仍是 Python 标准库加 ffmpeg 命令行。

**Tech Stack:** 同里程碑 2：电脑端 Python 3.14（只用标准库）+ `bin\ffmpeg.exe` / `ffprobe.exe`（9.1 essentials）；iPad 端 Swift 5、iOS 12.0、VideoToolbox、Metal；纯 Swift 逻辑在 GitHub Actions（macos-15、Xcode 16.4）上跑 `swift test`。

**Spec:** `docs/superpowers/specs/2026-12-03-step2-match-duet-design.md`（第 2 节目标表、3.3、4.1、4.2、6.1、6.2、6.5、8.2、第 12 节里程碑 3、第 13 节问题 5、第 14 节第 13、14 项）

**前置：** 里程碑 2 已验收（`docs/notes/step2-m2-acceptance.md`，有条件通过），`main` 已合并里程碑 1、2（7574ff1）。里程碑 2 转来的三件事：帧成对到达、按节拍显示多出的约 23 ms、心跳往返 99% 从 4.5 ms 变成 8.95 ms。

## 范围对照（设计第 12 节里程碑 3 一行，加主控 2026-12-04 傍晚实测后定的七项，逐条对任务）

内容：

- [x] 截屏改显卡内转色的路径（`vpp`），成为默认的前提是颜色关卡过、放视频时每秒真实新画面 ≥ 58、带内延迟不升；查清 dts 警告；smooth 模式同样评估 → 任务 2.0（先上机确认写法能跑、数出帧）、任务 2（路径进代码）、任务 2.1（颜色关卡，紧跟任务 2）、任务 9 第 1 步（dts）、任务 10（延迟对比和判定）、任务 16（落默认值）
- [x] 输出封装换成带长度的 FLV，去掉「等下一帧起始码」的一帧；回放和留存的码流不受影响；验证每帧到达不再等下一帧 → 任务 3（拆帧器、`--container`；FLV 下显式固定帧率）、任务 9 第 2、3 步（上机）、任务 10（延迟对比）、任务 16
- [x] ffmpeg 补帧：不补帧时静止画面的行为（ddagrab 的 `dup_frames`）、和 iPad 排队的配合；必要时电脑端拉开发帧间隔 → 任务 2.0（实测，和出帧数同一次跑；原任务 11 并入）、任务 15（条件任务，只在任务 13 里没有取法达标时派）
- [x] 编码器参数 `-async_depth`、`-latency` 对比，只留确有收益的 → 任务 12（两项合在一起测，有收益再拆）、任务 16
- [x] 设计 6.2 的 `sys.setswitchinterval` → 任务 4（`--switch-ms`）、任务 12（实测）、任务 16
- [x] iPad 显示：三种显示路径和两种缓冲取法（设计 8.2）加「立即显示」，在新截屏路径下重新比 → 任务 5（握手选项）、任务 6、7、8（iPad 端）、任务 13。带内能比的是「立即 / 按节拍排 1 帧 / 排 2 帧」，这三种完整比；四条上屏路径之间谁更早带内分不出（回报的都是同一个目标时刻），本里程碑只验可用性，真实上屏先后留给里程碑 5 相机
- [x] 心跳往返变慢的原因并修 → 任务 4（往返拆两程）、任务 7（iPad 端两处耗时）、任务 13 第 6 步（判定表）、任务 14（条件任务）或任务 16
- [x] 钩子回调延迟 99% ≤ 2 ms（已达标，保持）→ 任务 12（切换间隔对它的影响）、任务 18
- [x] 「编码器直接吃 BGRA」（设计第 12 节那一行里有）→ 里程碑 2 已提前做完（`bgra` 路径，放视频时掉帧，未做默认）；本里程碑的 `vpp` 是它的后继，不再重复

验收：

- [x] 带内视频延迟中位 ≤ 50 ms、95% ≤ 70 ms → 任务 18 第 2 步
- [x] 每周期恰好一帧 ≥ 99%；≥ 50 ms 卡顿 10 分钟 ≤ 1 次 → 任务 18 第 3 步
- [x] 钩子回调延迟 99% ≤ 2 ms → 任务 18 第 4 步
- [x] 每项改动留有前后对比数字 → 任务 1（改动前）、任务 10、12、13 各自的对比行、任务 18 的汇总表
- [x] 达不到时写清差距落在哪段、要不要动问题 5（编码器进主程序）→ 任务 18 第 6 步，出数据、请使用者定，不预设

里程碑 2 验收记录第 4 节转来的四条，去处：

- [x] 截屏出帧成对（当时写的是留给后面自写截屏程序）→ 根源已查明是 ffmpeg 补帧，本里程碑用命令行就能治：任务 2.0、2、10
- [x] 心跳往返 99% 8.95 ms、≥ 3 周期空拍偏多 → 任务 4、7、13；空拍随截屏路径和显示的取法一起在任务 10、13 的对比里看
- [x] native 比 smooth 的延迟高约 30 ms（2048 的截屏下载和 CPU 转色）→ `vpp` 路径把这两步都拿掉了，任务 10 两种模式并排量
- [x] 锁屏回归未测 → 任务 18 第 5 步

顺带做的两处（不在那一行里，写明免得被当成夹带）：

- 帧回报里的「提交显示」时刻改报**目标显示时刻**（任务 7）。规格 4.1 甲本来就这么定义；里程碑 2 报的是交给图层的那一刻，按节拍显示和立即显示之间差着不到一个刷新周期的口径差，不改就比不公平。新旧口径之差单独记一项统计，旧数字靠它换算。
- 里程碑 2 没测的锁屏回归（验收第 4 节第 4 条）放进任务 18 第 5 步，使用者在场时补。

## 已核实的事实（主控 2026-12-04 实测，和写计划时在本机查到的；实施时直接用）

| 事实 | 怎么查到的 |
|---|---|
| 现在的「native 60」每秒只有约 30 张真实新画面。ffmpeg 输出裸码流时默认按固定帧率补帧，补的重复帧紧贴真帧，这就是帧成对到达（间隔 6 / 27 ms）的根源。`-fps_mode passthrough` 下每秒真实新画面（2048×1536，静止，15 秒）：cpu709（4 线程）36、8 线程 39、cpu（BT.601）34、bgra 58；1600×1200 的 cpu709 是 53。浏览器全屏放 1080p 视频时：cpu709 35、bgra 42 | 主控实测，工具 `.superpowers/m3/flvprobe.py`（不在仓库）。判据是「每秒帧数」和间隔分布，必须在 `-fps_mode passthrough` 下数；测时要停掉日常副屏（两路截屏、编码互抢） |
| `-init_hw_device d3d11va=dx -filter_hw_device dx -f lavfi -i ddagrab=…,vpp_amf=format=nv12` 加 `-fps_mode passthrough -c:v h264_amf …` 能跑：静止 60 张/秒、间隔中位 15.6 ms、84% 落在 14～20 ms；浏览器放视频时仍 60 张/秒但间隔抖（14% 小于 5 ms，90% 分位 33.7 ms）；ffmpeg 约 0.3 核 | 同上 |
| 带显式色彩选项的写法 `…,vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio` 加 `h264_amf` 能跑：5 秒 300 帧、59～60 帧/秒（passthrough），退出码 0 | 主控 2026-12-04 晚实测。任务 2 的字符串就用它 |
| 这条路径的 dts 警告在输出到 null 时是 warning 级，原文形如 `205 >= 205`，偶发（相邻两帧时间戳相等）。两种真实封装下怎样、要不要处理没测；它转出来的色彩矩阵、范围和码流标记也没测 | 前半主控实测；后半〔未核实〕，任务 9 第 1 步、任务 2.1 核 |
| ffmpeg 对 FLV 默认不补帧：同一个输入，libx264 `-f h264` 出 119 帧（其中 59 帧是补的），`-f flv` 只出 60 帧 | 审查时实测。所以任务 3 在路径没指定帧同步方式、封装是 FLV 时显式写 `-fps_mode cfr` |
| 虚拟屏的截屏序号会变：内屏关着时虚拟屏是唯一一块屏，`output_idx` 是 0，不是 1；它在桌面上的位置也跟着变 | 主控 2026-12-04 晚实测。计划里的命令和工具一律用 `video.find_output`、`cursor.monitor_rect` 现查 |
| 失败过的写法：`hwmap=derive_device=amf,vpp_amf`（Function not implemented）、`hwdownload,format=bgra,hwupload,vpp_amf`（Invalid argument） | 主控实测 |
| `vpp_amf` 有 `color_profile`（bt601 / bt709 / bt2020）、`out_color_range`（studio / full）等选项；`h264_amf` 有 `-async_depth`、`-latency`、`-preencode`、`-aud`；`flv` 封装有 `-flvflags no_duration_filesize` | 本机 `bin\ffmpeg.exe -h filter=vpp_amf`、`-h encoder=h264_amf`、`-h muxer=flv`（只读）。显式写 `color_profile=bt709:out_color_range=studio` 之后能跑（见上）、转出来对不对〔未核实〕，任务 2.1 |
| FLV 封装下每帧读够就能交，比裸码流早一个帧间隔；两种封装的片 NAL 逐字节相同；色彩标记（`h264_metadata`）在 FLV 的参数集里照样读得到 | 写计划时用本计划的 `flv.py` 在本机跑过：2 帧/秒的测试源、libx264 软件编码 4 秒（不截屏、不占硬件编码器）。到达时刻：裸码流 0.14 / 0.62 / 1.12 / 1.64 / 2.14 / 2.64 秒，FLV 0.14 / 0.14 / 0.64 / 1.14 / 1.64 / 2.13 秒；7 帧对 7 帧；还原出的码流 ffprobe 读到 `tv / bt709 / bt709 / bt709`。`h264_amf` 的 FLV 输出〔未核实〕，任务 9 第 2、3 步 |
| 现在的拆帧器（`annexb.AccessUnitSplitter`）已经在看到下一帧开头的几个字节时就交出上一帧，所以裸码流多等的正好是一个帧间隔，不是更多 | 读代码（`feed` 末尾那段） |
| 里程碑 2 末 iPad 上是 9278c63（按刷新节拍显示、排 2 帧、连续 30 个周期深排就裁一帧）：实截恰好一帧 0.96；编码输出→提交显示中位 44 ms（立即显示时 21 ms）；心跳往返 99% 8.95 ms（立即显示版 4.5 ms）；≥ 3 个周期无新帧 7 分钟里 5 秒 | `docs/notes/step2-m2-acceptance.md` |
| 里程碑 2 的带内总延迟（翻转→提交显示）：native 60、cpu709，`base` 113.6 ms、`high_25m` 89.4 ms；smooth 82.5 / 84.2 ms。其中「翻转→编码输出」67～94 ms。同一组参数两次各 100 次翻转的中位能差 24 ms | `docs/notes/step2-m2-experiments.md` 第 6 节。所以本里程碑的对比 200 次翻转、对照和候选交替各跑两遍（任务 1 的基线为省时间用 100 次，量出来的噪声底偏大不偏小） |
| 里程碑 2 排除过的：虚拟屏改 120 Hz（恰好一帧 0.54）、`-async_depth 1`（0.57，当时只看了节奏没看延迟）、iPad 按到达相位自适应取帧（0.91，已回退） | M2 台账 |
| 自动化手段：iPad 自动截图（`.superpowers/ipad_shot.py`，pymobiledevice3 加开发者映像）；远程启动 App（`pymobiledevice3 developer dvt launch <包名>`，iOS 12 上是冷启动）；独立配置目录的 Edge 在虚拟屏全屏放视频当负载；程序自动切模式和缩放 | M2 台账、验收记录 |
| `main`（7574ff1）和本工作树的文件内容相同；本地的 `main` 分支是旧的，要从 `origin/main` 拉 | `git diff --stat HEAD origin/main` 无输出 |
| 电脑端测试基线：WSL（Python 3.12）394 个、跳过 10 个 | 写计划时在仓库现状上跑的 |
| `DEFAULT_MODE` 仍是 `"smooth"`（里程碑 2 任务 15 没改这一行），日常副屏靠 `--mode native` 启动 | 读 `pc/usbscreen/__main__.py`。本里程碑不改，见「不在本里程碑」 |

## Global Constraints

- 电脑端只用 Python 标准库加 `ffmpeg.exe` / `ffprobe.exe` 命令行，不引入第三方库（问题 5 未决）。
- iPad 部署目标 iOS 12.0，不用 iOS 13 及以上才有的接口。Swift 5。
- 协议第 2 版通用规则不变，不升版本号。本里程碑只在握手里加两个可选字段、在统计里加几个键；改了协议就同步 `shared/` 的样例和两端的测试。
- **分支：** 本里程碑在新分支 `m3-latency` 上做，从 `origin/main` 拉（任务 1 第 1 步）；推送只推 `git push origin m3-latency`，**绝不推 `main`**，也不再推 `m1-lifecycle`。合并由使用者定。
- 测试要在 WSL 和 Windows 上都通过：
  - WSL（仓库根目录）：`python3 -m unittest discover -s pc/tests -t pc -v`
  - Windows（从 WSL 调）：`WIN="$(wslpath -w "$PWD")" && cd /mnt/c && cmd.exe /c "cd /d $WIN && python -m unittest discover -s pc\tests -t pc -v"`
- 只动 iPad 端的任务（6、7、8、14）**不跑电脑端的全量测试**：主控可能正在上机量延迟，Windows 上跑全量会抢 CPU、搅乱数字；这几个任务靠 CI 验证。
- 动电脑端的实施者任务（2、3、4、5、15、16）每个都要跑 Windows 上的全量测试（跑之前问主控此刻有没有在上机测量，有就等它测完），并在回报里**照实写出 WSL 和 Windows 各自的 `Ran N tests` 和跳过数**（本计划写的用例数：WSL 的 Python 3.12 上跳过 10 个；Windows 的 Python 3.14 上不跳过，总数相同）。数字对不上先查原因，不要改期望值凑数。
- 只有 Windows 才有的东西（`ctypes.windll`、`tkinter` 窗口）必须在函数里才碰，WSL 上导入模块不能报错。
- 使用者正开着 `python -m usbscreen run` 在用副屏。**实施者不许启动、停止、重启它；不许运行会截屏、开窗口、改显示设置或占用硬件编码器的命令**（`python -m usbscreen run` / `probe` / `measure …` / `offline`、任何直接调 `bin\ffmpeg.exe` 的命令）。实施者只跑单元测试。这些命令都在标了【主控】或【主控 + 使用者】的步骤里。
- 截屏序号和虚拟屏在桌面上的位置不写死（内屏关着时序号是 0）：命令里用 `video.find_output` 查到的序号，工具里用 `cursor.monitor_rect`。
- 主控做上机实验时：先停日常副屏再测，测完恢复（任务 1 的对比工具自己会做，出错也恢复）；起 `run` 做实验时 `--dump-dir` 指到 `.superpowers\m3\dumps`（对比工具默认就是）；**隐私**：任何录屏、截屏之前先让虚拟屏全屏显示测试图或测试视频，录完只用数字核对内容，核完即删；日志、码流、截图都不进仓库（放 `.superpowers/m3/`，已被忽略）。
- **不整文件替换已有文件。** 改已有文件一律打补丁：里程碑 1、2 的审查修复都在现有代码里，整文件重写会把它们冲掉。现有注释没让改的不删、不缩短。
- 下面的代码块有两种：整文件（新建的文件）和补丁（` ```diff `，改已有文件）。补丁以仓库在本计划提交时的内容为底，按任务顺序依次生效；可以存成文件用 `git apply`，也可以照着手改，改完的文件必须和补丁的结果一致。
- 里程碑 1、2 的教训照旧：钩子回调不阻塞不发送；对端关闭后会话 2 秒内结束并写明原因；有意重启编码器时日志里不出现「画面源自行结束」；控制读线程里不做耗时操作。
- iPad App 只在 GitHub Actions 上编译。iOS 任务推送 `m3-latency` 触发；macOS 机器排队或被取消就重跑（`gh run rerun <id>`）。
- git 只在本工作树里用简单的单条命令；`git add` 只加本任务列出的文件。提交信息英文一句，末尾空一行后写：`Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`（一字不差，只这一条）。
- 公开仓库：代码、文档、提交信息里不出现人名、公司名、内网地址、个人路径、签名用的开发者标识。
- 代码注释和日志用中文，标识符用英文，沿用现有文件的风格。

## 协议改动速查

| 类型 | 名称 | 方向 | 内容 | 变化 |
|---|---|---|---|---|
| 8 | 握手 | 电脑→iPad（只在控制连接） | JSON | 加两个可选字段：`display`（`immediate` / `layer` / `timed` / `contents` / `metal`）、`queue`（1 或 2）。不带、类型不对、取值不认识的，iPad 各自按默认（`layer`、2）处理；旧 App 不看这两个字段 |
| 12、14 | 帧回报、亮度探测结果 | iPad→电脑 | 字段不变 | `t_present` 的含义从「交给图层的那一刻」改成**目标显示时刻**：按节拍显示时是这个刷新周期的目标时刻，不按节拍时是交出去之后最近的一个刷新时刻。没显示的帧仍填 0 |
| 5 | 统计 | iPad→电脑 | JSON | 加 `display`（实际生效的显示方式和排队深度，如 `"layer/2"`，不排队的只报 `"immediate"`）、`pong_us_max`（这一秒发一条心跳应答最长花了多少微秒）、`tick_ms_max`（主线程处理一个刷新周期最长花了多少毫秒）、`present_lead_ms`（这一秒各帧「交给图层 → 目标显示时刻」的平均，毫秒）。后两个这一秒没有样本时不带。另有 `display_error`（请求的显示方式造不出来或某一帧画不出来时的原因文字），只在出了错的那一秒带 |

电脑端日志新增：`PC {...}` 里的 `rtt_up_ms`、`rtt_down_ms`（一次心跳往返拆成的上行、下行）；固定写法 `模式 …，色彩 (…)，缩放 N%，封装 <h264|flv>`（封装排在行尾）、`显示方式 <名字|默认>，排队 <1|2|默认>（…）`、`解释器线程切换间隔 N ms`。

## 文件结构

```
shared/
  protocol-v2-vectors.json    修改  加 1 条带显示选项的握手样例（24 → 25）
pc/usbscreen/
  video.py         修改  Capture 加 pre、fps_mode；CAPTURES 加 vpp；sync_args（FLV 下显式固定帧率）；CONTAINER、encode_args(container=)；
                         VideoSource 按命令结尾选拆帧器；（条件任务 15）spaced
  flv.py           新建  FlvSplitter：FLV 字节流 → 一帧一块的 Annex-B
  offline.py       修改  encode_cmd 带上路径的前置参数
  control.py       修改  心跳往返拆两程；handshake(extra=)
  protocol.py      修改  DISPLAYS、QUEUES 两张表
  session.py       修改  run_session(hello_extra=)；（条件任务 15）min_gap_ms
  measure.py       修改  汇总加往返两程、iPad 两处耗时、显示方式、卡顿折算、新旧口径之差
  __main__.py      修改  --container、--display、--queue、--switch-ms；（条件任务 15）--min-gap-ms
pc/tests/
  test_flv.py      新建
  test_video_cmd.py test_video_source.py test_offline.py test_control.py test_measure.py
  test_main_supervise.py test_protocol_v2.py test_session.py                       修改
ios/
  Core/Sources/USBScreenCore/DisplayOptions.swift  新建  DisplayKind、DisplayOptions、Vsync.next、YCbCr 系数
  Core/Sources/USBScreenCore/PacingStats.swift     修改  tick_ms_max、present_lead_ms
  Core/Tests/USBScreenCoreTests/CoreTests.swift    修改
  Sources/Presenters.swift                         新建  Presenter 协议；系统视频图层（立即 / 带时刻）、图层内容、Metal 三种实现；失败原因
  Sources/VideoDecoder.swift                       修改  解码输出声明 Metal 兼容
  Sources/Server.swift                             修改  握手内容交给 App；心跳应答耗时；（条件任务 14）控制读线程优先级
  Sources/App.swift                                修改  显示方式可切；目标显示时刻；每拍耗时；display_error
docs/notes/
  step2-m3-experiments.md     新建（主控）  任务 1、2.0、2.1、9～13 的数据
  step2-m3-acceptance.md      新建（主控）  验收记录
  step2-measure-procedures.md 修改          加第 12、13 节
```

主控工具（不进仓库，放 `.superpowers/m3/`）：`flvprobe.py`（已有，任务 2.0 第 1 步改成现查截屏序号）、`ab.py`（任务 1 第 2 步存）、`flvcheck.py`（任务 9）、`vppcolor.py`（任务 2.1 备用）。

---

### Task 1: 【主控】开分支、存对比工具、量「改动前」的数字

这一任务不派给实施者。要停日常副屏约 12 分钟，做之前跟使用者说一声。

**Files:**
- Create: `docs/notes/step2-m3-experiments.md`
- Create（不进仓库）: `.superpowers/m3/ab.py`

**Interfaces:**
- Produces: 分支 `m3-latency`；对比工具 `ab.py`（任务 9～13、18 都用它）；实验记录第 1 节「改动前」的两行数字（native、smooth），后面每项改动都和它比。

- [ ] **Step 1: 开分支**

Run: `git fetch origin`
Run: `git switch -c m3-latency origin/main`
Run: `git cherry-pick <本计划的提交号>`（计划是在旧分支上提交的，带过来）
Run: `git push -u origin m3-latency`
Expected: `git log --oneline -2` 第一行是本计划的提交，第二行是 7574ff1。之后所有提交都在这个分支上，推送只用 `git push origin m3-latency`。

- [ ] **Step 2: 存对比工具**

把下面的脚本存成 `.superpowers/m3/ab.py`（这个目录已被忽略，不进仓库）。它做一件事：按给定的参数跑一轮，出一行能和别的轮次并排比的数字。汇总部分写计划时用假日志试过；起进程、放视频那部分沿用里程碑 2 `pacing_ab.py` 的写法，**第一次跑时先看它打印的两行是否合理**（秒数接近 `--still` / `--video`、电脑每秒帧数在 60 上下）。各段的边界记的是日志行号，不比时刻（跨零点也不会错）；虚拟屏在桌面上的位置现查；出错也会恢复日常副屏；解码出错时留存的码流默认放 `.superpowers/m3/dumps`。

```python
"""里程碑 3 的对比实验一键跑（主控工具，不进仓库）。Windows，pc 目录运行：

    python ..\\.superpowers\\m3\\ab.py <标签> [--latency 次数] [--still 秒] [--video 秒] [--ping 秒] [--no-restore] -- <给 usbscreen 的参数…>

步骤：停掉日常副屏 → （--latency 大于 0 时）measure latency 测带内延迟 → run：先静止 --still 秒，再用独立配置的 Edge
在虚拟屏全屏放视频 --video 秒（0 就不放）→ 两段各出一行汇总，追加到 ..\\.superpowers\\m3\\ab.tsv → 恢复日常副屏（出错也恢复）。
不录屏、不截图；虚拟屏上只会出现黑白翻转窗口和测试视频。虚拟屏在桌面上的位置运行时现查，不写死。
--ping：把心跳间隔临时改成这么多秒（查心跳往返用，如 0.1）。这时电脑端每个心跳间隔写一条统计，
「电脑每秒帧数」一列不能看，只看心跳那几列。
"""
import datetime
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, ".")
from usbscreen import measure, video  # noqa: E402

PY = sys.executable
FF = r"..\bin\ffmpeg.exe"
OUT = r"..\.superpowers\m3"
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
DAILY = r"python -m usbscreen run --mode native --ffmpeg ..\bin\ffmpeg.exe > ..\run-daily.log 2>&1"
KEYS = ["display", "fps_min", "one_frame_tick_ratio", "stall_seconds", "stall_per_10min", "out2present_ms_p50",
        "out2present_ms_p95", "present_lead_ms_median", "queue_avg_median", "late_drop", "rtt_n", "rtt_ms_p99", "rtt_up_ms_p99",
        "rtt_down_ms_p99", "pong_us_max", "tick_ms_max", "hook_cb_us_p99", "decode_errors", "realigns", "keyframe_requests"]
# 心跳间隔要在进程里改，所以带 --ping 时不走 python -m，改用这一小段启动
PING_RUN = ("import sys; from usbscreen import control, __main__ as m; "
            "control.ControlChannel.PING_INTERVAL = float(sys.argv[1]); sys.exit(m.main(sys.argv[2:]))")


def kill():
    """停掉所有 usbscreen 进程和 ffmpeg（两路截屏、编码会互相抢）。"""
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -match 'usbscreen' } | "
                    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; Get-Process ffmpeg -ErrorAction SilentlyContinue | Stop-Process -Force"])


def screen_origin(args):
    """虚拟屏左上角在桌面上的位置（放视频的窗口开在这里）。按 --mode 的分辨率现查；查不到退回 (1920, 0)。"""
    mode = video.MODES[args[args.index("--mode") + 1] if "--mode" in args else "smooth"]
    try:
        from usbscreen import cursor
        return cursor.monitor_rect(mode.width, mode.height)[:2]
    except Exception as e:
        print(f"查不到虚拟屏的位置（{e}），按 (1920, 0) 放视频")
        return 1920, 0


def edge(on, origin=(1920, 0)):
    if on:
        prof = os.path.abspath(r"..\.superpowers\m2\edgeprof")
        url = "file:///" + os.path.abspath(r"..\.superpowers\m2\web1080.mp4").replace("\\", "/")
        subprocess.Popen([EDGE, f"--user-data-dir={prof}", "--no-first-run", "--autoplay-policy=no-user-gesture-required",
                          f"--window-position={origin[0]},{origin[1]}", "--kiosk", "--edge-kiosk-type=fullscreen", url])
    else:
        subprocess.run(["powershell", "-NoProfile", "-Command",
                        "Get-CimInstance Win32_Process -Filter \"Name='msedge.exe'\" | Where-Object { $_.CommandLine -match 'edgeprof' } | "
                        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"])


def line_count(path):
    """日志现在有几行。各段的边界记行号，不比时刻：跨零点也不会错。"""
    with open(path, "rb") as f:
        return f.read().count(b"\n")


def fps_per_second(lines):
    """电脑每秒发出几帧：每条「PC {...}」里 bytes 列表的长度。返回 (最少, 中位, 最多) 或 None。"""
    found = (re.search(r'"bytes": \[([^\]]+)\]', l) for l in lines)
    n = sorted(m.group(1).count(",") + 1 for m in found if m)
    return (n[0], n[len(n) // 2], n[-1]) if n else None


def rtt_detail(lines):
    """心跳往返：90% 分位，和超过 5 ms 的条数 / 总条数。"""
    rtt = measure.parse_log(lines)[1].get("rtt_ms", [])
    return f"{measure.percentile(rtt, 90)}", f"{sum(1 for v in rtt if v > 5)}/{len(rtt)}"


def row(tag, part, lines):
    s = measure.summarize_log(lines)
    return ([tag, part, str(s["ipad_seconds"]), "/".join(map(str, fps_per_second(lines) or ()))]
            + [str(s.get(k)) for k in KEYS] + list(rtt_detail(lines)))


def latency(args, flips):
    """跑 measure latency，返回 ({段名: (中位, 95%, 99%)}, 配成的次数, 原始输出)。超时（iPad 没连上）按没配成算。"""
    try:
        text = subprocess.run([PY, "-m", "usbscreen", "measure", "latency", "--flips", str(flips), "--ffmpeg", FF, *args],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=flips * 1.5 + 120).stdout
    except subprocess.TimeoutExpired as e:
        text = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
    out = {}
    for name, a, b, c in re.findall(r"^(.+?): 中位 ([\d.]+) ms，95% ([\d.]+) ms，99% ([\d.]+) ms", text, re.M):
        out[name] = (float(a), float(b), float(c))
    n = re.search(r"带内视频延迟：(\d+) 次翻转", text)
    return out, int(n.group(1)) if n else 0, text


def main():
    argv = sys.argv[1:]
    cut = argv.index("--")
    mine, args = argv[:cut], argv[cut + 1:]
    tag = mine[0]
    opt = lambda name, default, kind=int: kind(mine[mine.index(name) + 1]) if name in mine else default
    flips, still, video_s, ping = opt("--latency", 100), opt("--still", 60), opt("--video", 90), opt("--ping", 0.0, float)
    if "--dump-dir" not in args:
        args += ["--dump-dir", os.path.join(OUT, "dumps")]      # 解码出错时留存的码流也放进忽略目录
    os.makedirs(OUT, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%m%d-%H%M%S")
    log_path = os.path.join(OUT, f"ab-{tag}-{stamp}.log")
    lat_text, marks = "未测", []
    kill()
    time.sleep(2)
    try:
        if flips > 0:
            segs, n, raw = latency(args, flips)
            with open(os.path.join(OUT, f"ab-{tag}-{stamp}-latency.txt"), "w", encoding="utf-8") as f:
                f.write(raw)
            tot, enc = segs.get("合计：翻转 → 提交显示"), segs.get("翻转 → 编码输出")
            lat_text = (f"{n} 次 | 翻转→显示 中位/95%/99% {tot[0]}/{tot[1]}/{tot[2]} | 翻转→编码输出 中位 {enc[0]}" if tot and enc
                        else f"没配成（{n} 次）")
            kill()
            time.sleep(2)
        origin = screen_origin(args)
        head = [PY, "-c", PING_RUN, str(ping)] if ping > 0 else [PY, "-m", "usbscreen"]
        with open(log_path, "w", encoding="utf-8") as f:
            p = subprocess.Popen([*head, "run", "--ffmpeg", FF, *args], stdout=f, stderr=subprocess.STDOUT)
            try:
                time.sleep(12)                                  # 连上、首帧、对时
                marks.append(line_count(log_path))
                time.sleep(still)
                marks.append(line_count(log_path))
                if video_s > 0:
                    edge(True, origin)
                    time.sleep(8)                               # 等视频真的放起来
                    marks.append(line_count(log_path))
                    time.sleep(video_s)
                    marks.append(line_count(log_path))
            finally:
                edge(False)
                p.kill()
                kill()
        lines = open(log_path, encoding="utf-8", errors="replace").read().splitlines()
        head = ["标签", "时段", "秒", "电脑每秒帧数 最少/中位/最多"] + KEYS + ["rtt_ms_p90", "rtt 超过 5 ms 的条数/总条数"]
        rows = [row(tag, "静止", lines[marks[0]:marks[1]])]
        if len(marks) == 4:
            rows.append(row(tag, "放视频", lines[marks[2]:marks[3]]))
        tsv = os.path.join(OUT, "ab.tsv")
        new = not os.path.exists(tsv)
        with open(tsv, "a", encoding="utf-8") as f:
            if new:
                f.write("\t".join(head + ["带内延迟", "参数"]) + "\n")
            for r in rows:
                f.write("\t".join(r + [lat_text, " ".join(args)]) + "\n")
        print(f"[{tag}] 参数：{' '.join(args)}\n  带内延迟：{lat_text}")
        for r in rows:
            print("  " + r[1] + "：" + "，".join(f"{k} {v}" for k, v in zip(head[2:], r[2:])))
        print(f"  日志 {log_path}", flush=True)
    finally:
        if "--no-restore" not in mine:
            kill()
            subprocess.Popen(["cmd", "/c", DAILY], creationflags=0x08000000)


if __name__ == "__main__":
    main()
```

读法：`one_frame_tick_ratio` 是「恰好一帧」的占比；`stall_per_10min` 是「≥ 3 个周期没有新帧」折算到每 10 分钟的秒数；`out2present_ms_*` 是编码输出到显示；`present_lead_ms_median`、`rtt_up_ms_p99`、`rtt_down_ms_p99`、`pong_us_max`、`tick_ms_max`、`display` 要等任务 4 和新 App（任务 7）之后才有数，之前是 `None`。末尾两列 `rtt_ms_p90`、「超过 5 ms 的条数 / 总条数」是心跳往返的细看，配 `--ping 0.1` 用（任务 13 第 6 步）。

- [ ] **Step 3: 量改动前**

Run（Windows 命令提示符，`pc` 目录）: `python ..\.superpowers\m3\ab.py base-native --latency 100 --still 60 --video 90 --no-restore -- --mode native`
Run: `python ..\.superpowers\m3\ab.py base-smooth --latency 100 --still 60 --video 90 --no-restore -- --mode smooth`
Run: `python ..\.superpowers\m3\ab.py base-native2 --latency 100 --still 60 --video 90 -- --mode native`（第二遍 native：看同一组参数两遍差多少，这就是后面判「有没有收益」的噪声底；跑完自动恢复日常副屏）
Expected: 每轮两行（静止、放视频）加一行带内延迟。native 的量级应和里程碑 2 接近：翻转→显示中位 90 ms 上下，恰好一帧 0.96 上下。差得远先查原因（iPad 上是不是 9278c63、虚拟屏是不是 2048×1536 @ 200%）。

- [ ] **Step 4: 写实验记录第 1 节并提交**

新建 `docs/notes/step2-m3-experiments.md`，写：

```markdown
# 第 2 步里程碑 3 实验记录

## 1. 改动前（<日期>）

被测版本：电脑端 `m3-latency` 分支（任务 1，代码同 main 7574ff1），iPad App 构建号 `9278c63`。
工具：`.superpowers/m3/ab.py`（不进仓库）：停日常副屏 → `measure latency` 100 次翻转 → 静止 60 秒 → Edge 在虚拟屏全屏放 1080p 视频 90 秒。
口径：这一节的「提交显示」是交给图层的那一刻（旧口径）。

### 1.1 现在的「60 帧」里有多少真实新画面（主控 2026-12-04，`-fps_mode passthrough`，2048×1536，各 15 秒）

（「已核实的事实」表前两行的数字原样抄到这里：各路径静止和放视频时的每秒帧数、vpp 的间隔分布和 CPU。）

### 1.2 带内延迟和显示节奏

| 轮次 | 翻转→显示 中位 / 95% / 99% ms | 翻转→编码输出 中位 ms | 时段 | 电脑每秒帧数 最少/中位/最多 | 恰好一帧 | 卡顿秒数（每 10 分钟） | 编码输出→显示 中位 / 95% ms | 心跳往返 99% ms | 钩子回调 99% µs |
|---|---|---|---|---|---|---|---|---|---|
| base-native | | | 静止 / 放视频 | | | | | | |
| base-native2 | | | 静止 / 放视频 | | | | | | |
| base-smooth | | | 静止 / 放视频 | | | | | | |

两遍 native 的差（噪声底）：翻转→显示中位差 __ ms，恰好一帧差 __。
```

把 `ab.tsv` 里的数填进表（`__` 和空格都填上）。

Run: `git add docs/notes/step2-m3-experiments.md`
Run: `git commit -m "M3 experiments: baseline latency and pacing before any change" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 2.0: 【主控】`vpp` 的写法能不能跑、每秒出几张；补帧关掉会怎样

不派给实施者，排在任务 2 之前：先确认要写进代码的那个滤镜字符串在这台机器上起得来。不连 iPad，用 `.superpowers/m3/flvprobe.py`。要停日常副屏。结果写进实验记录第 2 节（出帧）和第 4 节（补帧）。

**Files:**
- Modify: `docs/notes/step2-m3-experiments.md`（第 2 节前半、第 4 节）

**Interfaces:**
- Produces: `vpp 的滤镜尾部 = vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio`（任务 2 照这个写）；`dup_frames 保持 1`；放视频时帧间隔的分布（任务 13 第 5 步判断要不要派任务 15 的依据）。

已经有的结果（主控 2026-12-04 晚实测，直接记进记录）：带显式色彩选项的写法能跑，native 下 5 秒 300 帧、59～60 帧/秒（`-fps_mode passthrough`），退出码 0。**任务 2 的字符串不用改。** 下面两步补齐剩下的数。

- [ ] **Step 1: 把 `flvprobe.py` 里写死的截屏序号改成现查**

虚拟屏的截屏序号会变（内屏关着时虚拟屏是唯一一块屏，序号是 0，不是 1）。`flvprobe.py` 里 `SRC`、`B` 两处的 `output_idx=1` 改成运行时查，`edge()` 里窗口位置同理：

```python
IDX = video.find_output(FF, 2048, 1536)          # 测 smooth 时换成 1600, 1200
B = f"ddagrab=output_idx={IDX}:framerate=60:draw_mouse=0"
```

`edge()` 里的 `--window-position=1920,0` 换成虚拟屏左上角的实际位置（`from usbscreen import cursor`，`cursor.monitor_rect(2048, 1536)[:2]`）。本计划里凡是直接写 ffmpeg 命令的地方，截屏序号一律现查，不写死。

- [ ] **Step 2: 一次跑完出帧数和补帧**

末尾的调用换成（`D`、`P` 是它里面已有的变量；`B0` 是关掉 ddagrab 补帧的截屏源）：

```python
T = "vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio"
B0 = B + ":dup_frames=0"
run("annexb", P, "静止 vpp 补帧开", B + "," + T, D)
run("annexb", P, "静止 vpp 补帧关", B0 + "," + T, D)
edge(True)
run("annexb", P, "放视频 vpp 补帧开", B + "," + T, D)
run("annexb", P, "放视频 vpp 补帧关", B0 + "," + T, D)
edge(False)
```

native 跑完再跑 smooth 的「补帧开」两行：先用 `python -m usbscreen run --mode smooth --ffmpeg ..\bin\ffmpeg.exe` 起一下再停（它会把虚拟屏切到 1600×1200、缩放 150%），`IDX` 按 1600×1200 重查，测完用 `--mode native` 同样起一下切回来。

Expected（要核的假设）：「补帧开」两行约 900 帧（15 秒 × 60），静止时「14～20ms 的间隔」八成以上；「静止 补帧关」只有几帧（画面不变就不出帧）；放视频时两者接近。

- [ ] **Step 3: 结论并写记录**

| 看到的 | 结论 |
|---|---|
| 和预期一致 | `dup_frames` 保持默认的 1。关掉的话静止时没有帧：iPad 连续 2 秒没有帧解出来会要完整帧（`VideoDecoder.checkStall`），等于静止时每 2 秒重启一次编码器；规格 6.5 也要求保留（靠后续帧把静止画面补清楚）。不改代码 |
| 「静止 补帧开」明显不到 60 张 | ddagrab 自己没按 60 出：记下数字，**停下汇报**（后面的「恰好一帧」上不去就是这里的原因） |
| 放视频时每秒帧数最少的那一秒低于 58 | 记下，任务 10 第 2 步按「帧数不够」走 |
| 放视频时「补帧关」的间隔明显比「补帧开」匀 | 记下两者的 p10 / p50 / p90 和「< 5 ms」占比；补帧开着时 ddagrab 的定时器和桌面刷新在打架。不在这里改，带进任务 13 第 5 步的选法 |

六行原样贴进实验记录（第 2 节放出帧数，第 4 节放补帧的对比和结论）。

Run: `git add docs/notes/step2-m3-experiments.md`
Run: `git commit -m "M3 experiments: vpp frame counts; turning frame duplication off leaves a still screen with no frames" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 2: 截屏路径加 `vpp`（画面不出显存）；路径自带前置参数和帧同步方式

**Files:**
- Modify: `pc/usbscreen/video.py`
- Modify: `pc/usbscreen/offline.py`
- Modify: `pc/tests/test_video_cmd.py`
- Modify: `pc/tests/test_offline.py`

**Interfaces:**
- Consumes: 现有的 `video.Capture(tail, color, tag)`、`CAPTURES`、`capture_args`、`file_filter`、`ffmpeg_cmd`、`offline.encode_cmd`。
- Produces:
  - `video.Capture(tail, color, tag, pre=(), fps_mode=None)`：`pre` 是输入之前的全局参数，`fps_mode` 是 `-fps_mode` 的值（`None` 表示不写）。旧的三字段写法照样能用。
  - `video.CAPTURES["vpp"]`；`--capture vpp` 自动可选（命令行的可选值取自这张表）。
  - `video.sync_args(capture) -> list`；`ffmpeg_cmd` 把它放在 `-c:v` 之前。`encode_args` 的返回值不变（不含 `-fps_mode`，离线筛选自己写了一份）。
  - `video.file_filter("vpp")` = `"format=bgra,hwupload," + tail`；`offline.encode_cmd` 把路径的 `pre` 放在输入之前。
- 默认值不动：`CAPTURE` 仍是 `"cpu709"`，三条旧路径的命令和原来逐项相同（有测试盯着）。`vpp` 成不成默认由任务 2.1、10 判，任务 16 改。

说明：`vpp` 条目里写的滤镜是 `vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio`（规格 6.4 要求转色写明矩阵和范围）。这个写法主控已实测能跑（任务 2.0）；转出来的颜色对不对由任务 2.1 的颜色关卡核，不对就在任务 16 改这一行。

- [ ] **Step 1: 改测试（先红）**

```diff
diff --git a/pc/tests/test_video_cmd.py b/pc/tests/test_video_cmd.py
--- a/pc/tests/test_video_cmd.py
+++ b/pc/tests/test_video_cmd.py
@@ -59,14 +59,36 @@
             self.assertEqual(video.path_color(), (0, 0))
             self.assertEqual(video.encode_args()[2:4], ["-rc", "cqp"])
 
-    def test_paths_are_the_three_that_work_and_never_draw_the_mouse(self):
-        self.assertEqual(sorted(video.CAPTURES), ["bgra", "cpu", "cpu709"])
-        for name in video.CAPTURES:
+    def test_paths_are_the_four_that_work_and_never_draw_the_mouse(self):
+        self.assertEqual(sorted(video.CAPTURES), ["bgra", "cpu", "cpu709", "vpp"])
+        for name in ("bgra", "cpu", "cpu709"):          # 下载到内存的三条：没有前置参数，用 ffmpeg 默认的帧同步
             with self.subTest(name):
                 args = video.capture_args(name, 2, 30)
                 self.assertEqual(args[:5], ["-fflags", "nobuffer", "-f", "lavfi", "-i"])
                 self.assertTrue(args[5].startswith("ddagrab=output_idx=2:framerate=30:draw_mouse=0,hwdownload,format=bgra"))
                 self.assertNotIn("device_idx", args[5])
+                self.assertEqual((video.CAPTURES[name].pre, video.CAPTURES[name].fps_mode), ((), None))
+                self.assertEqual(video.sync_args(name), [])
+                self.assertNotIn("-fps_mode", video.ffmpeg_cmd("f", 2, capture=name))
+
+    def test_vpp_path_stays_on_the_gpu_and_passes_frames_through(self):
+        cmd = video.ffmpeg_cmd("f", 1, capture="vpp")
+        # 建设备的两个全局参数在输入之前；滤镜图里没有 hwdownload；截到几帧编几帧
+        self.assertEqual(cmd[:13], ["f", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
+                                    "-init_hw_device", "d3d11va=dx", "-filter_hw_device", "dx", "-f", "lavfi", "-i"])
+        self.assertEqual(cmd[13], "ddagrab=output_idx=1:framerate=60:draw_mouse=0,"
+                                  "vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio")
+        self.assertEqual(cmd[14:17], ["-fps_mode", "passthrough", "-c:v"])
+        self.assertNotIn("hwdownload", cmd[13])
+        self.assertEqual(video.capture_args("vpp", 3, 30)[-1].split(",")[0], "ddagrab=output_idx=3:framerate=30:draw_mouse=0")
+        self.assertEqual(video.sync_args("vpp"), ["-fps_mode", "passthrough"])
+        self.assertEqual((video.path_color("vpp"), video.CAPTURES["vpp"].tag), ((1, 0), video.COLOR_TAG))
+        self.assertEqual(cmd[-3:], ["-f", "h264", "pipe:1"])
+
+    def test_capture_entries_written_with_three_fields_still_work(self):
+        # 主控的临时脚本里有按三个字段写的 Capture(...)：前置参数和帧同步有默认值
+        c = video.Capture("hwdownload,format=bgra", (0, 0), None)
+        self.assertEqual((c.pre, c.fps_mode), ((), None))
 
     def test_colour_config_and_stream_tag_come_from_the_path_together(self):
         # 标了 BT.709 的路径，画面配置里也必须说 BT.709；没标的路径两头都是「未指定」
@@ -80,7 +102,7 @@
         self.assertEqual(video.CAPTURES["cpu"].tag, None)          # 实际是 BT.601，不标
         self.assertEqual(video.CAPTURES["cpu709"].color, (1, 0))
         # bgra：AMF 实际转成 BT.709 有限范围，却自标全范围；必须用完整标记覆盖（探测记录、实验记录 3.2）
-        self.assertEqual(tuple(video.CAPTURES["bgra"]), ("hwdownload,format=bgra", (1, 0), video.COLOR_TAG))
+        self.assertEqual(tuple(video.CAPTURES["bgra"]), ("hwdownload,format=bgra", (1, 0), video.COLOR_TAG, (), None))
         self.assertEqual(video.ffmpeg_cmd("f", 0, capture="cpu709")[-6],
                          "h264_metadata=video_full_range_flag=0:colour_primaries=1:"
                          "transfer_characteristics=1:matrix_coefficients=1,dump_extra")
@@ -103,6 +125,9 @@
         self.assertEqual(video.file_filter("cpu709"),
                          "format=bgra,scale=out_color_matrix=bt709:out_range=limited:threads=4,format=nv12")
         self.assertEqual(video.file_filter("bgra"), "format=bgra")
+        # 显卡内的路径：文件输入先转成 BGRA 再上传成显卡帧，后面和截屏时一样
+        self.assertEqual(video.file_filter("vpp"),
+                         "format=bgra,hwupload,vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio")
 
     def test_encode_args_end_with_the_container_and_no_output(self):
         self.assertEqual(video.encode_args()[-2:], ["-f", "h264"])
```

```diff
diff --git a/pc/tests/test_offline.py b/pc/tests/test_offline.py
--- a/pc/tests/test_offline.py
+++ b/pc/tests/test_offline.py
@@ -50,6 +50,15 @@
         self.assertLess(cmd.index("ref.mkv"), i)                           # 是输出选项，在输入之后
         self.assertEqual(plain[plain.index("-fps_mode") + 1], "passthrough")
 
+    def test_encode_cmd_creates_the_gpu_device_for_the_vpp_path(self):
+        cmd = offline.encode_cmd("ff", ["-i", "ref.mkv"], "vpp", offline.CANDIDATES["base"], "o.h264")
+        i = cmd.index("-init_hw_device")
+        self.assertEqual(cmd[i:i + 4], ["-init_hw_device", "d3d11va=dx", "-filter_hw_device", "dx"])
+        self.assertLess(i, cmd.index("-i"))                                # 全局选项，在输入之前
+        self.assertTrue(cmd[cmd.index("-vf") + 1].startswith("format=bgra,hwupload,vpp_amf="))
+        self.assertEqual(cmd.count("-fps_mode"), 1)                        # 帧同步只写一次（encode_args 里不带）
+        self.assertNotIn("-init_hw_device", offline.encode_cmd("ff", ["-i", "r"], "cpu709", offline.CANDIDATES["base"], "o"))
+
     def test_ref_frames_cmd_counts_packets(self):
         self.assertEqual(offline.ref_frames_cmd("fp", "ref.mkv"),
                          ["fp", "-v", "error", "-select_streams", "v:0", "-count_packets",
```

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 397 tests`，`FAILED (failures=2, errors=4, skipped=10)`。失败的是 `test_paths_are_the_four_…`、`test_colour_config_…`；报错的是 `test_vpp_path_…`、`test_capture_entries_…`、`test_file_filter_…`、`test_encode_cmd_creates_the_gpu_device_…`。

- [ ] **Step 2: 实现**

```diff
diff --git a/pc/usbscreen/video.py b/pc/usbscreen/video.py
--- a/pc/usbscreen/video.py
+++ b/pc/usbscreen/video.py
@@ -32,7 +32,10 @@
 #   tail  ddagrab 后面的滤镜；
 #   color 画面配置消息里的 (色彩矩阵, 范围)：(1, 0) 是 BT.709 有限范围，(0, 0) 是「未指定」；
 #   tag   写进码流的色彩标记（码流滤镜），None 表示不标。标记必须和这条路径实际转出来的颜色一致，标错比不标更糟。
-Capture = collections.namedtuple("Capture", "tail color tag")
+#   pre   ffmpeg 输入之前要加的全局参数（显卡内的滤镜要先建好设备）；
+#   fps_mode  ffmpeg 的帧同步方式。None 是 ffmpeg 对裸码流输出的默认（按固定帧率补帧、丢帧）；
+#             "passthrough" 是截到几帧就编几帧，不补不丢。
+Capture = collections.namedtuple("Capture", "tail color tag pre fps_mode", defaults=((), None))
 CAPTURES = {
     # 第 1 步起一直在用：swscale 默认转成 BT.601 有限范围，协议里没有 601 的取值，所以不标
     "cpu": Capture("hwdownload,format=bgra,format=nv12", (0, 0), None),
@@ -47,6 +50,14 @@
     # 不是默认：放视频时集成显卡 3D 引擎被占满，bgra 掉帧（原生 60 帧时每秒只出 24～53 帧，见 experiments 4.3）。
     # 留作可选（--capture bgra），不放视频、想省 CPU 时用
     "bgra": Capture("hwdownload,format=bgra", (1, 0), COLOR_TAG),
+    # 画面不出显存：ddagrab 的显卡帧直接交给 AMF 的转色滤镜（vpp_amf）转成 NV12，再给 h264_amf。
+    # 不下载到内存、不在 CPU 上转色。主控实测（2048×1536，-fps_mode passthrough）：静止每秒 60 张真实新画面、
+    # 间隔中位 15.6 ms，浏览器放视频时仍是 60 张；ffmpeg 约 0.3 核。同样条件下 cpu709 只有 35～39 张，
+    # 现在看到的「60 帧」有一半是 ffmpeg 按固定帧率补出来的重复帧（docs/notes/step2-m3-experiments.md 第 1 节）。
+    # 所以这条路径必须配 passthrough：补帧会把均匀的帧重新挤成一对一对。
+    # 滤镜里写明 BT.709 有限范围，码流照 cpu709 的办法打标记；实际转出来是不是这样由颜色关卡核（同一份记录第 2 节）
+    "vpp": Capture("vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio", (1, 0), COLOR_TAG,
+                   ("-init_hw_device", "d3d11va=dx", "-filter_hw_device", "dx"), "passthrough"),
 }
 CAPTURE = "cpu709"    # 默认的截屏路径：放视频时出帧也稳在 60，颜色是标明的 BT.709（docs/notes/step2-m2-experiments.md 4.3、4.4）
 # 默认的编码参数，两种模式共用：High 档 CBR 25 Mbps，即离线筛选里的 high_25m 加上不跳帧、不填充
@@ -65,13 +76,23 @@
 
 def capture_args(capture, output_idx, fps):
     """截屏那一段的命令行参数。"""
-    graph = f"ddagrab=output_idx={output_idx}:framerate={fps}:draw_mouse=0," + CAPTURES[capture].tail
-    return ["-fflags", "nobuffer", "-f", "lavfi", "-i", graph]
+    c = CAPTURES[capture]
+    graph = f"ddagrab=output_idx={output_idx}:framerate={fps}:draw_mouse=0," + c.tail
+    return ["-fflags", "nobuffer", *c.pre, "-f", "lavfi", "-i", graph]
+
+
+def sync_args(capture):
+    """这条路径的帧同步参数（输出选项，放在 -c:v 之前）；用 ffmpeg 默认时是空表。"""
+    mode = CAPTURES[capture].fps_mode
+    return ["-fps_mode", mode] if mode else []
 
 
 def file_filter(capture):
     """同一条转色路径用在文件或测试源输入上时 -vf 的值（不截屏；探测和离线筛选用）。"""
-    return CAPTURES[capture].tail.replace("hwdownload,", "", 1)
+    tail = CAPTURES[capture].tail
+    if tail.startswith("hwdownload,"):
+        return tail.replace("hwdownload,", "", 1)
+    return "format=bgra,hwupload," + tail   # 显卡内的路径：文件输入先上传成显卡帧（要配这条路径的 pre 参数）
 
 
 def encode_args(bitrate_m=15, enc_args=None, capture=None):
@@ -86,10 +107,11 @@
 
 def ffmpeg_cmd(ffmpeg, output_idx, fps=60, bitrate_m=15, capture=None, enc_args=None):
     # ddagrab 之后必须 hwdownload：显卡帧直接给 h264_amf 在这个 ffmpeg 上不通（SubmitInput error 18，见 step2-m2-probe.md）
+    # 例外是 vpp 路径：显卡帧先过 vpp_amf，出来的是 AMF 自己的帧，h264_amf 收
     # 不指定 capture 时走 CAPTURE（现在是 cpu709）：转色放在 CPU 上，不和浏览器、桌面合成抢显卡，放视频时不掉帧
     capture = CAPTURE if capture is None else capture
     return [ffmpeg, "-hide_banner", "-loglevel", "error", *capture_args(capture, output_idx, fps),
-            *encode_args(bitrate_m, enc_args, capture), "pipe:1"]
+            *sync_args(capture), *encode_args(bitrate_m, enc_args, capture), "pipe:1"]
 
 
 def parse_resolution(log):
```

```diff
diff --git a/pc/usbscreen/offline.py b/pc/usbscreen/offline.py
--- a/pc/usbscreen/offline.py
+++ b/pc/usbscreen/offline.py
@@ -45,7 +45,9 @@
     """用和实际截屏同一条转色路径（连同它的色彩标记），把文件输入编成 .h264。input_args 是 -i 及其前面的输入选项。"""
     # -fps_mode passthrough：输入有几帧就出几帧。不加的话 ffmpeg 对裸 h264 输出按固定帧率补帧
     # （参考片段截屏漏帧时 592 帧会被补成 600 帧），PSNR 按序号对就错位了
-    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *input_args, "-vf", video.file_filter(capture),
+    # 显卡内的路径（vpp）要先建设备：它的 pre 参数是全局选项，放在输入之前
+    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *video.CAPTURES[capture].pre, *input_args,
+            "-vf", video.file_filter(capture),
             "-fps_mode", "passthrough", *video.encode_args(enc_args=enc_args + _ALWAYS, capture=capture), out_path]
 
 
```

- [ ] **Step 3: 全量测试**

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 397 tests`，`OK (skipped=10)`
Run（Windows）: 见 Global Constraints 的命令
Expected: `Ran 397 tests`，`OK`

- [ ] **Step 4: 提交**

Run: `git add pc/usbscreen/video.py pc/usbscreen/offline.py pc/tests/test_video_cmd.py pc/tests/test_offline.py`
Run: `git commit -m "PC: add the vpp capture path (GPU colour conversion, frames passed through); capture paths carry their own pre-input args and frame sync mode" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 2.1: 【主控】`vpp` 的颜色关卡

不派给实施者，紧跟任务 2 做（要用任务 2 的 `--capture vpp`）。颜色不对的话后面拿 `vpp` 量出来的延迟都白量，所以排在所有对比之前。iPad 上还是 9278c63，够用。要停日常副屏。结果写进实验记录第 2 节后半。

**Files:**
- Modify: `docs/notes/step2-m3-experiments.md`（第 2 节后半）
- Create（不进仓库，备用）: `.superpowers/m3/vppcolor.py`

**Interfaces:**
- Consumes: 任务 2 的 `--capture vpp`、`.superpowers/ipad_shot.py`、`.superpowers/shot_colors.py`。
- Produces: `颜色关卡 = 通过 / 不过`（任务 10 第 2 步、任务 16 用）；不过时 `vpp` 实际转成了什么。

- [ ] **Step 1: 第一、二项（不上 iPad）：标记读不读得到、转出来是不是 BT.709 有限范围**

Run: `python -m usbscreen offline --paths --capture vpp --size 2048x1536 --fps 30 --ffmpeg ..\bin\ffmpeg.exe --out ..\.superpowers\m3\paths`
Run: `..\bin\ffprobe.exe -v error -select_streams v:0 -show_entries stream=profile,level,color_range,color_space,color_transfer,color_primaries -of default=nw=1 ..\.superpowers\m3\paths\path-vpp.h264`
Expected: 第一条打印 `vpp | 能用 | bt709 有限范围（偏差 ≤ 3，次优 ≥ 偏差 + 3） | 线对对比度 1.0/1.0/1.0 上下 | …`；第二条读到 `color_range=tv`、`color_space=bt709`、`color_transfer=bt709`、`color_primaries=bt709`。

`vpp | 不能用：…`（测试图是内存里的帧，要先 `hwupload` 才能进 `vpp_amf`，这一步在这个 ffmpeg 上可能不通，和主控试过的 `hwdownload,…,hwupload,vpp_amf` 是同一类失败）时换实截的办法，并把「offline 下 vpp 不通」记下来（任务 16 要用）：把下面的脚本存成 `.superpowers/m3/vppcolor.py`，停掉日常副屏后跑 `python ..\.superpowers\m3\vppcolor.py vpp`。它在虚拟屏上全屏放测试图、用这条路径实截 3 秒（截屏序号现查）、读最后一帧的色条、读码流标记，然后删掉码流（没实跑过，第一次跑先看它有没有报错）。

```python
"""vpp 路径转出来的颜色（主控工具，不进仓库；只在 offline --paths 走不通时用）。Windows，pc 目录运行，先停日常副屏：

    python ..\\.superpowers\\m3\\vppcolor.py [截屏路径名，默认 vpp]

做法：虚拟屏全屏显示测试图 → 用这条路径实截 3 秒存成码流 → 关掉测试图 → 取最后一帧（不做范围换算）读 8 条色条，
判是哪种矩阵和范围 → ffprobe 读码流里的色彩标记 → 删掉码流和取出的帧。屏幕上只有测试图，没有别的内容。
"""
import os
import subprocess
import sys
import time

sys.path.insert(0, ".")
from usbscreen import measure_ui, offline, quality, video  # noqa: E402

FF, FP = r"..\bin\ffmpeg.exe", r"..\bin\ffprobe.exe"
OUT = r"..\.superpowers\m3"
name = sys.argv[1] if len(sys.argv) > 1 else "vpp"
mode = video.MODES["native"]
w, h = mode.width, mode.height
enc, raw = os.path.join(OUT, "vppcolor.h264"), os.path.join(OUT, "vppcolor.yuv")
chart = subprocess.Popen([sys.executable, "-m", "usbscreen", "measure", "chart", "--mode", "native"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    time.sleep(4)
    cmd = video.ffmpeg_cmd(FF, video.find_output(FF, w, h), fps=10, capture=name)
    cmd = cmd[:-1] + ["-t", "3", "-y", enc]
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
finally:
    chart.kill()
if r.returncode:
    raise SystemExit("实截失败：" + r.stderr[-400:])
try:
    subprocess.run([FF, "-hide_banner", "-loglevel", "error", "-y", "-i", enc, "-f", "rawvideo", "-pix_fmt", "yuv420p", raw],
                   check=True)
    size = w * h * 3 // 2
    with open(raw, "rb") as f:
        f.seek(-size, os.SEEK_END)
        yuv = f.read(size)
    ranked = quality.classify_bars(offline.bar_samples(yuv, w, h), measure_ui.BARS)
    for err, matrix, full in ranked[:2]:
        print(f"{matrix} {'全' if full else '有限'}范围：色条最大偏差 {err}")
    print("线对对比度和图案 PSNR：", offline.chart_metrics(yuv[:w * h], w, h, ranked[0][1], ranked[0][2]))
    tags = subprocess.run([FP, "-v", "error", "-select_streams", "v:0", "-show_entries",
                           "stream=profile,level,color_range,color_space,color_transfer,color_primaries",
                           "-of", "default=nw=1", enc], capture_output=True, text=True).stdout
    print(tags)
finally:
    for path in (enc, raw):
        if os.path.exists(path):
            os.remove(path)
```

| 结果 | 结论 |
|---|---|
| 色条最接近 bt709 有限、偏差 ≤ 3、次优偏差至少大 3；标记四项都对 | 第一、二项通过 |
| 最接近的是 bt601 或全范围 | 用临时脚本把滤镜尾部换成不带色彩选项的 `vpp_amf=format=nv12` 再测一次（照里程碑 2 `.superpowers/m2/run_bgra.py` 的写法：`video.CAPTURES["vpp"] = video.CAPTURES["vpp"]._replace(tail="vpp_amf=format=nv12")`，然后 `m.main([...])`）；两种写法都不是 bt709 有限 → 颜色关卡不过（协议和 iPad 只认 BT.709 有限） |
| 标记读不到或不对 | `h264_metadata` 对这条路径出的码流不起作用：**停下汇报** |

- [ ] **Step 2: 第三项（上 iPad）：回传和截图**

Run: `python -m usbscreen measure fidelity --mode native --capture vpp --ffmpeg ..\bin\ffmpeg.exe`
Expected: `色条：最接近 bt709 有限范围，最大偏差 ≤ 3`；`一致：正文最佳、色条、配置 都是 bt709 有限`；停下后 0.5 s 正文亮度 PSNR ≥ 40 dB（里程碑 2 的 cpu709 是 59～61 dB，低于 55 要记一笔）；线对对比度三项 ≥ 0.98。

再起一个用 `vpp` 的副屏（`python -m usbscreen run --mode native --capture vpp --ffmpeg ..\bin\ffmpeg.exe --dump-dir ..\.superpowers\m3\dumps`），截图量色条和灰阶，截完停掉：

Run: `python ..\.superpowers\ipad_shot.py ..\.superpowers\shots\m3-vpp.png --mode native`
Run: `python ..\.superpowers\shot_colors.py ..\.superpowers\shots\m3-vpp.png 2048 1536`
Expected: 色条每通道与纯色差 ≤ 8，灰阶每级与 32、64、…、224 差 ≤ 6（里程碑 2 的线；当时实测差 ≤ 3 和 ≤ 1）。

- [ ] **Step 3: 结论并写记录**

三项都过 = **颜色关卡通过**，往下做。不过：`vpp` 不能做默认，任务 9、10 里的 `<路径>` 换成 `cpu709`（FLV 和显示方式照测），`vpp` 只留作可选。三项的原始输出贴进实验记录第 2 节。

Run: `git add docs/notes/step2-m3-experiments.md`
Run: `git commit -m "M3 experiments: colour gate for the vpp capture path" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 3: 输出封装可选 FLV：每帧读够就交，不等下一帧

**Files:**
- Create: `pc/usbscreen/flv.py`
- Create: `pc/tests/test_flv.py`
- Modify: `pc/usbscreen/video.py`
- Modify: `pc/usbscreen/__main__.py`
- Modify: `pc/tests/test_video_cmd.py`
- Modify: `pc/tests/test_video_source.py`
- Modify: `pc/tests/test_main_supervise.py`

**Interfaces:**
- Consumes: 任务 2 之后的 `video.py`（`sync_args`、`encode_args`、`ffmpeg_cmd`）。
- **封装和补帧有牵连**：ffmpeg 对裸码流默认按固定帧率补帧，对 FLV 默认不补（同一个输入，libx264 实测 `-f h264` 出 119 帧其中 59 帧是补的，`-f flv` 只出 60 帧）。所以 `sync_args(capture, container)`：路径自己没指定帧同步方式、封装又是 FLV 时，显式写 `-fps_mode cfr`，否则 `cpu709` 这类路径一换封装帧数掉一半。路径自己指定了的（`vpp` 的 passthrough）照路径的来。
- Produces:
  - `flv.FlvSplitter`：`feed(bytes) -> [一帧的 Annex-B 字节]`、`flush() -> []`，和 `annexb.AccessUnitSplitter` 同一个接口；流不对抛 `flv.FlvError`（`ValueError` 的子类）。参数集拼在它后面第一帧的前面，所以下游 `video.split_frame`、`StreamTap`、`FileSource`、回放文件都不用改。
  - `video.CONTAINERS = ("h264", "flv")`、`video.CONTAINER = "h264"`（默认不动，任务 16 改）；`video.encode_args(…, container="h264")`；`video.ffmpeg_cmd(…, container=None)`（`None` 取 `CONTAINER`）；`video.sync_args(capture, container="h264")`。
  - `VideoSource(cmd)`：`cmd` 以 `-f flv <输出>` 结尾就用 `FlvSplitter`，否则照旧。流不是 FLV 时结束迭代，原因进 `stderr_tail()`。
  - 命令行 `--container {h264,flv}`；「模式 …」那行日志末尾加 `，封装 <名字>`。
- 发给 iPad 的消息一个字节都不变：仍是「画面配置」带 SPS、PPS，「画面帧」带长度前缀的片 NAL。

- [ ] **Step 1: 写拆帧器的测试（先红）**

新建 `pc/tests/test_flv.py`：

```python
import unittest

from usbscreen import video
from usbscreen.flv import FlvError, FlvSplitter, parse_avcc

SPS, PPS = b"\x67\x64\x00\x32\xac", b"\x68\xee\x3c\x80"
IDR, P1, P2 = b"\x65\x88\x80\x01", b"\x41\x9a\x01", b"\x41\x9b\x02\x03"
SC = b"\x00\x00\x00\x01"

HEADER = b"FLV\x01\x01" + (9).to_bytes(4, "big") + bytes(4)  # 文件头 + 第一个 PreviousTagSize


def tag(kind, body, ts=0):
    """一个完整的 tag：11 字节头 + 内容 + 4 字节 PreviousTagSize。"""
    head = bytes([kind]) + len(body).to_bytes(3, "big") + (ts & 0xFFFFFF).to_bytes(3, "big") + bytes([ts >> 24]) + bytes(3)
    return head + body + (11 + len(body)).to_bytes(4, "big")


def avcc(sps=(SPS,), pps=(PPS,), size_len=4):
    rec = bytes([1, 0x64, 0, 0x32, 0xFC | (size_len - 1), 0xE0 | len(sps)])
    for s in sps:
        rec += len(s).to_bytes(2, "big") + s
    rec += bytes([len(pps)])
    for s in pps:
        rec += len(s).to_bytes(2, "big") + s
    return rec


def seq_header(**kw):
    return tag(9, b"\x17\x00\x00\x00\x00" + avcc(**kw))


def frame(nals, key=False, size_len=4, ts=0):
    body = bytes([0x17 if key else 0x27, 1, 0, 0, 0]) + b"".join(len(n).to_bytes(size_len, "big") + n for n in nals)
    return tag(9, body, ts)


STREAM = HEADER + tag(18, b"\x02\x00\x0aonMetaData") + seq_header() + frame([IDR], key=True) + frame([P1], ts=16) + frame([P2], ts=33)
WANT = [SC + SPS + SC + PPS + SC + IDR, SC + P1, SC + P2]


class FlvSplitterTest(unittest.TestCase):
    def test_whole_stream_gives_annexb_frames_with_parameter_sets_on_the_first(self):
        s = FlvSplitter()
        self.assertEqual(s.feed(STREAM), WANT)
        self.assertEqual(s.flush(), [])

    def test_any_chunking_gives_the_same_frames(self):
        for step in (1, 2, 3, 7, 11, 13, 64):
            with self.subTest(step):
                s, got = FlvSplitter(), []
                for i in range(0, len(STREAM), step):
                    got += s.feed(STREAM[i:i + step])
                self.assertEqual(got, WANT)

    def test_frame_is_handed_over_as_soon_as_its_last_byte_arrives(self):
        # 这就是换封装的目的：不等后面那 4 字节的 PreviousTagSize，更不等下一帧
        s = FlvSplitter()
        self.assertEqual(s.feed(HEADER + seq_header()), [])
        idr = frame([IDR], key=True)
        self.assertEqual(s.feed(idr[:-5]), [])              # 内容还差一个字节
        self.assertEqual(s.feed(idr[-5:-4]), [WANT[0]])     # 内容的最后一个字节到了：立刻交
        self.assertEqual(s.feed(idr[-4:]), [])
        p = frame([P1])
        self.assertEqual(s.feed(p[:-4]), [WANT[1]])

    def test_downstream_split_frame_sees_the_same_thing_as_with_raw_annexb(self):
        s = FlvSplitter()
        first, second, _ = s.feed(STREAM)
        self.assertEqual(video.split_frame(first), (SPS, PPS, [IDR], True))
        self.assertEqual(video.split_frame(second), (None, None, [P1], False))

    def test_multi_slice_frames_and_non_slice_nals_stay_in_one_frame(self):
        sei = b"\x06\x05\x01\x80"
        s = FlvSplitter()
        got = s.feed(HEADER + seq_header() + frame([sei, IDR, IDR + b"\x09"], key=True))
        self.assertEqual(got, [SC + SPS + SC + PPS + SC + sei + SC + IDR + SC + IDR + b"\x09"])
        self.assertEqual(video.split_frame(got[0])[2], [IDR, IDR + b"\x09"])

    def test_nal_length_size_comes_from_the_sequence_header(self):
        s = FlvSplitter()
        got = s.feed(HEADER + seq_header(size_len=2) + frame([IDR], key=True, size_len=2) + frame([P1], size_len=2))
        self.assertEqual(got, WANT[:2])

    def test_a_new_sequence_header_is_attached_to_the_next_frame_only(self):
        s = FlvSplitter()
        sps2 = b"\x67\x4d\x00\x28"
        got = s.feed(STREAM + seq_header(sps=(sps2,)) + frame([IDR], key=True) + frame([P1]))
        self.assertEqual(got[3:], [SC + sps2 + SC + PPS + SC + IDR, SC + P1])

    def test_audio_script_and_end_of_sequence_tags_are_skipped(self):
        s = FlvSplitter()
        data = HEADER + tag(8, b"\xaf\x00\x12\x10") + seq_header() + frame([IDR], key=True) + tag(9, b"\x17\x02\x00\x00\x00")
        self.assertEqual(s.feed(data), WANT[:1])

    def test_header_longer_than_nine_bytes_is_honoured(self):
        s = FlvSplitter()
        head = b"FLV\x01\x01" + (12).to_bytes(4, "big") + b"abc" + bytes(4)
        self.assertEqual(s.feed(head + seq_header() + frame([IDR], key=True)), WANT[:1])

    def test_incomplete_tail_is_dropped_on_flush(self):
        s = FlvSplitter()
        self.assertEqual(s.feed(STREAM[:-10]), WANT[:2])
        self.assertEqual(s.flush(), [])
        self.assertEqual(s.feed(b""), [])

    def test_garbage_raises(self):
        cases = {
            "不是 FLV": b"\x00\x00\x00\x01\x67\x64\x00\x32\xac\x00",
            "不是 H.264": HEADER + tag(9, b"\x12\x00\x00\x00\x00\x01"),
            "视频 tag 太短": HEADER + tag(9, b"\x17\x01"),
            "NAL 长度超出": HEADER + seq_header() + tag(9, b"\x17\x01\x00\x00\x00" + (99).to_bytes(4, "big") + IDR),
            "NAL 长度为 0": HEADER + seq_header() + tag(9, b"\x17\x01\x00\x00\x00" + bytes(4)),
            "长度字段不完整": HEADER + seq_header() + tag(9, b"\x17\x01\x00\x00\x00" + b"\x00\x00"),
            "tag 过大": HEADER + bytes([9]) + (5 * 1024 * 1024).to_bytes(3, "big") + bytes(7),
            "参数集版本": HEADER + tag(9, b"\x17\x00\x00\x00\x00" + b"\x02" + avcc()[1:]),
            "参数集截断": HEADER + tag(9, b"\x17\x00\x00\x00\x00" + avcc()[:-2]),
        }
        for name, data in cases.items():
            with self.subTest(name):
                with self.assertRaises(FlvError):
                    FlvSplitter().feed(data)

    def test_parse_avcc(self):
        self.assertEqual(parse_avcc(avcc()), (4, [SPS], [PPS]))
        self.assertEqual(parse_avcc(avcc(sps=(SPS, SPS + b"\x01"), pps=(PPS, PPS), size_len=1)),
                         (1, [SPS, SPS + b"\x01"], [PPS, PPS]))
        for bad in (b"", avcc()[:6], avcc()[:8]):
            with self.assertRaises(FlvError):
                parse_avcc(bad)

    def test_tag_without_nals_keeps_parameter_sets_for_the_next_frame(self):
        s = FlvSplitter()
        got = s.feed(HEADER + seq_header() + tag(9, b"\x17\x01\x00\x00\x00") + frame([IDR], key=True))
        self.assertEqual(got, WANT[:1])


if __name__ == "__main__":
    unittest.main()
```

```diff
diff --git a/pc/tests/test_video_cmd.py b/pc/tests/test_video_cmd.py
--- a/pc/tests/test_video_cmd.py
+++ b/pc/tests/test_video_cmd.py
@@ -136,6 +136,44 @@
                                                          "-maxrate", "20M"])
             self.assertEqual(video.encode_args(bitrate_m=10)[6:10], ["-b:v", "10M", "-maxrate", "15M"])
 
+    def test_flv_container_ends_the_command_differently_and_keeps_the_colour_tag(self):
+        cmd = video.ffmpeg_cmd("f", 1, container="flv")
+        self.assertEqual(cmd[-6:], ["-flush_packets", "1", "-flvflags", "no_duration_filesize", "-f", "flv", "pipe:1"][1:])
+        # 参数集由 FLV 自己的参数集 tag 带：不再 dump_extra；色彩标记照打
+        self.assertEqual(cmd[cmd.index("-bsf:v") + 1], video.COLOR_TAG)
+        plain = video.ffmpeg_cmd("f", 1, capture="cpu", container="flv")     # 不打标记的路径：整个 -bsf:v 都不要
+        self.assertNotIn("-bsf:v", plain)
+        self.assertEqual(plain[plain.index("-g") + 2:], ["-flush_packets", "1", "-flvflags", "no_duration_filesize",
+                                                         "-f", "flv", "pipe:1"])
+        self.assertEqual(plain[plain.index("-c:v") - 2:plain.index("-c:v")], ["-fps_mode", "cfr"])
+        self.assertEqual(video.encode_args(container="flv")[-2:], ["-f", "flv"])
+        vpp = video.ffmpeg_cmd("f", 1, capture="vpp", container="flv")       # 路径自己定了帧同步方式的，照路径的来
+        self.assertEqual((vpp[14:16], vpp[-3:]), (["-fps_mode", "passthrough"], ["-f", "flv", "pipe:1"]))
+        self.assertEqual(vpp.count("-fps_mode"), 1)
+
+    def test_flv_keeps_constant_frame_rate_for_paths_that_rely_on_duplicated_frames(self):
+        # ffmpeg 对裸码流默认按固定帧率补帧，对 FLV 默认不补：路径没指定帧同步方式时，换成 FLV 要显式写 cfr，
+        # 否则出不满 60 张的路径（cpu709 等）帧数会掉一半
+        for name in ("cpu", "cpu709", "bgra"):
+            with self.subTest(name):
+                cmd = video.ffmpeg_cmd("f", 1, capture=name, container="flv")
+                i = cmd.index("-fps_mode")
+                self.assertEqual(cmd[i:i + 3], ["-fps_mode", "cfr", "-c:v"])
+                self.assertLess(cmd.index("-i"), i)                           # 输出选项，在输入之后
+                self.assertNotIn("-fps_mode", video.ffmpeg_cmd("f", 1, capture=name, container="h264"))
+        self.assertEqual(video.sync_args("cpu709"), [])
+        self.assertEqual(video.sync_args("cpu709", "flv"), ["-fps_mode", "cfr"])
+        self.assertEqual(video.sync_args("vpp", "flv"), ["-fps_mode", "passthrough"])
+
+    def test_container_default_is_read_at_call_time_and_checked(self):
+        self.assertEqual((video.CONTAINERS, video.CONTAINER), (("h264", "flv"), "h264"))
+        with mock.patch.object(video, "CONTAINER", "flv"):
+            self.assertEqual(video.ffmpeg_cmd("f", 1)[-3:], ["-f", "flv", "pipe:1"])
+            self.assertEqual(video.ffmpeg_cmd("f", 1, container="h264")[-3:], ["-f", "h264", "pipe:1"])
+            self.assertEqual(video.encode_args()[-2:], ["-f", "h264"])       # 离线筛选不跟着变
+        with self.assertRaises(ValueError):
+            video.ffmpeg_cmd("f", 1, container="mkv")
+
     def test_unknown_capture_is_an_error(self):
         with self.assertRaises(KeyError):
             video.ffmpeg_cmd("f", 0, capture="nope")
```

```diff
diff --git a/pc/tests/test_video_source.py b/pc/tests/test_video_source.py
--- a/pc/tests/test_video_source.py
+++ b/pc/tests/test_video_source.py
@@ -53,5 +53,56 @@
         self.assertIsNotNone(s._p.poll())
 
 
+def _flv_tag(kind, body):
+    return bytes([kind]) + len(body).to_bytes(3, "big") + bytes(7) + body + (11 + len(body)).to_bytes(4, "big")
+
+
+_AVCC = bytes([1, 0x64, 0, 0x32, 0xFF, 0xE1, 0, 2]) + SPS[4:] + bytes([1, 0, 2]) + PPS[4:]
+_FLV = (b"FLV\x01\x01" + (9).to_bytes(4, "big") + bytes(4) + _flv_tag(9, b"\x17\x00\x00\x00\x00" + _AVCC)
+        + _flv_tag(9, b"\x17\x01\x00\x00\x00" + (4).to_bytes(4, "big") + IDR[4:])
+        + _flv_tag(9, b"\x27\x01\x00\x00\x00" + (3).to_bytes(4, "big") + P1[4:]))
+
+
+class FlvVideoSourceTest(unittest.TestCase):
+    """命令以 -f flv <输出> 结尾时，VideoSource 按 FLV 拆帧；交出来的仍是 Annex-B 的一帧。"""
+
+    def _source(self, script):
+        return VideoSource(_cmd(script) + ["-f", "flv", "pipe:1"])   # python -c 后面多出来的参数不影响脚本
+
+    def test_flv_output_becomes_annexb_frames_without_waiting_for_the_next_one(self):
+        # 写完两帧后进程一直不退出：第二帧后面没有「下一帧」，裸码流的切法会一直等，FLV 立刻交出
+        s = self._source(f"w.write({_FLV!r});w.flush();import time;time.sleep(600)")
+        got = []
+
+        def run():
+            for f in s.frames():
+                got.append(f)
+
+        t = threading.Thread(target=run, daemon=True)
+        t.start()
+        try:
+            deadline = time.monotonic() + 5
+            while len(got) < 2 and time.monotonic() < deadline:
+                time.sleep(0.02)
+            self.assertEqual(got, [SPS + PPS + IDR, P1])
+        finally:
+            s.close()                                    # 断言不过也要把子进程收掉，不留一个睡 10 分钟的进程
+            t.join(2)
+        self.assertFalse(t.is_alive())
+
+    def test_output_that_is_not_flv_ends_the_source_with_a_reason(self):
+        s = self._source(_ALL)                           # 写出的是裸码流，命令却说是 FLV
+        try:
+            self.assertEqual(list(s.frames()), [])
+            self.assertIn("不是预期的 FLV", s.stderr_tail())
+        finally:
+            s.close()
+
+    def test_raw_command_still_uses_the_annexb_splitter(self):
+        s = VideoSource(_cmd(_ALL))
+        self.assertEqual(list(s.frames()), [SPS + PPS + IDR, P1, P2])
+        s.close()
+
+
 if __name__ == "__main__":
     unittest.main()
```

```diff
diff --git a/pc/tests/test_main_supervise.py b/pc/tests/test_main_supervise.py
--- a/pc/tests/test_main_supervise.py
+++ b/pc/tests/test_main_supervise.py
@@ -277,6 +277,20 @@
         self.assertEqual(cmd[i + 1:i + 5], ["-rc", "qvbr", "-qvbr_quality_level", "22"])
         self.assertTrue(any("截屏路径 cpu709，编码参数 -rc qvbr -qvbr_quality_level 22，色彩 (1, 0)" in l for l in self.logs))
 
+    def test_container_reaches_the_ffmpeg_command_and_the_mode_line(self):
+        self.go()
+        self.assertEqual(self.calls[0][2][-3:], ["-f", "h264", "pipe:1"])          # 默认见 video.CONTAINER
+        self.assertTrue(any("模式 smooth：" in l and l.endswith("，封装 h264") for l in self.logs), self.logs)
+        self.setUp()
+        self.a.container = "flv"
+        self.go()
+        self.assertEqual(self.calls[0][2][-3:], ["-f", "flv", "pipe:1"])
+        self.assertTrue(any("模式 smooth：" in l and l.endswith("，封装 flv") for l in self.logs), self.logs)
+        self.setUp()
+        with mock.patch.object(video, "CONTAINER", "flv"):                           # 模块默认值改了，不带参数也跟着变
+            self.go()
+        self.assertEqual(self.calls[0][2][-3:], ["-f", "flv", "pipe:1"])
+
     def test_switch_changes_display_mode_then_looks_up_the_new_rect(self):
         self.a.mode, self.a.switch = "native", True
         order = []
@@ -436,7 +450,7 @@
                     mock.patch.object(usbscreen, "display", display, create=True):
                 self.go(rect=(1920, 0, 3968, 1536))
             line = next(l for l in self.logs if l.startswith("模式 native"))
-            self.assertTrue(line.endswith(want), line)
+            self.assertTrue(line.endswith(want + "，封装 h264"), line)   # 封装排在缩放后面
 
     def test_smooth_scale_note(self):
         for scale, want in ((150, "色彩 (1, 0)，缩放 150%"),
@@ -448,7 +462,7 @@
                     mock.patch.object(usbscreen, "display", display, create=True):
                 self.go()
             line = next(l for l in self.logs if l.startswith("模式 smooth"))
-            self.assertTrue(line.endswith(want), line)
+            self.assertTrue(line.endswith(want + "，封装 h264"), line)
 
     def test_without_switch_flag_display_module_is_not_touched(self):
         with mock.patch.dict(sys.modules, {"usbscreen.display": None}):   # 一导入就报错
```

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `FAILED (failures=5, errors=7, skipped=10)`（`tests.test_flv` 整个导入失败算 1 个报错；`test_scale_is_logged_…`、`test_smooth_scale_note` 两个旧用例也红，因为它们现在要求行尾有封装）。

- [ ] **Step 2: 实现拆帧器**

新建 `pc/usbscreen/flv.py`：

```python
"""把 ffmpeg 输出的 FLV 字节流增量拆成「一帧一块」，交出去的仍是 Annex-B（和 annexb.AccessUnitSplitter 同一个接口）。

为什么要 FLV：裸 Annex-B 没有长度，一帧收没收完要等下一帧的开头出现才知道，每帧白等一个帧间隔；
FLV 每个 tag 开头就写着长度，读够就交。

只认本程序用得到的那一种：H.264（AVC）视频 tag。
  文件头 9 字节（"FLV"、版本、标志、头长 u32）+ 4 字节 PreviousTagSize；
  之后每个 tag：类型 u8（9 是视频，18 是脚本数据，8 是音频）、内容长度 u24、时间戳 u24 + 高 8 位、流号 u24，
  接着是内容，再接 4 字节 PreviousTagSize。
  视频 tag 的内容：第 1 字节低 4 位是编码（7 = AVC）；第 2 字节 0 = 参数集（AVCDecoderConfigurationRecord）、
  1 = 一帧的 NAL（每个前面带长度）、2 = 序列结束；再 3 字节合成时间偏移；其后是数据。
"""

_START = b"\x00\x00\x00\x01"
_TAG_HEADER = 11
_VIDEO, _AVC = 9, 7
MAX_TAG = 4 * 1024 * 1024  # 单个 tag 的内容上限，和协议的单条消息上限相同；超过就当流坏了（25 Mbps 下一帧不到 1 MB）


class FlvError(ValueError):
    """字节流不是本程序认得的 FLV。"""


def parse_avcc(rec):
    """AVCDecoderConfigurationRecord → (NAL 长度占几个字节, [SPS…], [PPS…])。"""
    if len(rec) < 7 or rec[0] != 1:
        raise FlvError("参数集记录的版本不是 1")
    size_len = (rec[4] & 3) + 1
    pos, sets = 5, []
    for mask in (0x1F, 0xFF):  # 先 SPS（个数只占低 5 位），再 PPS
        if pos >= len(rec):
            raise FlvError("参数集记录不完整")
        count, pos, group = rec[pos] & mask, pos + 1, []
        for _ in range(count):
            n = int.from_bytes(rec[pos:pos + 2], "big") if pos + 2 <= len(rec) else 0
            if n == 0 or pos + 2 + n > len(rec):
                raise FlvError("参数集记录不完整")
            group.append(bytes(rec[pos + 2:pos + 2 + n]))
            pos += 2 + n
        sets.append(group)
    return size_len, sets[0], sets[1]


class FlvSplitter:
    """feed(字节) → 这次收齐的帧（Annex-B，每个 NAL 前 4 字节起始码）列表。

    参数集 tag 不单独交出：存下来，拼在它后面第一帧的前面（等同裸码流时 dump_extra 的效果，
    下游照旧从每个世代的第一帧里取 SPS、PPS）。一帧的内容读够就交，不等它后面那 4 字节，更不等下一帧。
    流不对抛 FlvError。
    """

    def __init__(self):
        self._buf = bytearray()
        self._started = False   # 文件头读过了
        self._skip = 0          # 还要丢掉多少字节（文件头剩余部分、上一个 tag 后面的 PreviousTagSize）
        self._size_len = 4
        self._extra = b""       # 等着拼到下一帧前面的参数集（Annex-B）

    def feed(self, data):
        self._buf += data
        buf, out = self._buf, []
        while True:
            if self._skip:
                n = min(self._skip, len(buf))
                del buf[:n]
                self._skip -= n
                if self._skip:
                    break
            if not self._started:
                if len(buf) < 9:
                    break
                if buf[:3] != b"FLV":
                    raise FlvError("开头不是 FLV")
                self._started = True
                self._skip = int.from_bytes(buf[5:9], "big") + 4
                continue
            if len(buf) < _TAG_HEADER:
                break
            size = int.from_bytes(buf[1:4], "big")
            if size > MAX_TAG:
                raise FlvError(f"tag 内容 {size} 字节，超过上限")
            if len(buf) < _TAG_HEADER + size:
                break
            if buf[0] & 0x1F == _VIDEO:
                au = self._video(bytes(buf[_TAG_HEADER:_TAG_HEADER + size]))
                if au:
                    out.append(au)
            del buf[:_TAG_HEADER + size]
            self._skip = 4
        return out

    def _video(self, body):
        if len(body) < 5:
            raise FlvError("视频 tag 太短")
        if body[0] & 0x0F != _AVC:
            raise FlvError(f"视频 tag 的编码是 {body[0] & 0x0F}，不是 H.264")
        kind, data = body[1], body[5:]
        if kind == 0:
            self._size_len, sps, pps = parse_avcc(data)
            self._extra = b"".join(_START + n for n in sps + pps)
            return None
        if kind != 1:
            return None  # 序列结束
        parts, pos, n = [self._extra], 0, self._size_len
        while pos < len(data):
            size = int.from_bytes(data[pos:pos + n], "big") if pos + n <= len(data) else 0
            pos += n
            if size == 0 or pos + size > len(data):
                raise FlvError("NAL 长度不对")
            parts += [_START, data[pos:pos + size]]
            pos += size
        if len(parts) == 1:
            return None  # 没有任何 NAL 的 tag：不交，参数集留给下一帧
        self._extra = b""
        return b"".join(parts)

    def flush(self):
        """流结束。没收完的 tag 不是完整的一帧，丢掉。"""
        self._buf = bytearray()
        return []
```

- [ ] **Step 3: 接进命令、画面源和命令行**

```diff
diff --git a/pc/usbscreen/video.py b/pc/usbscreen/video.py
--- a/pc/usbscreen/video.py
+++ b/pc/usbscreen/video.py
@@ -10,6 +10,7 @@
 import time
 
 from .annexb import AccessUnitSplitter, nal_units
+from .flv import FlvError, FlvSplitter
 
 _NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
 
@@ -69,6 +70,13 @@
             "-frame_skipping", "0", "-filler_data", "0"]
 
 
+# ffmpeg 输出用哪种封装。"h264" 是裸 Annex-B：一帧收没收完要等下一帧的开头出现才知道，每帧多等一个帧间隔。
+# "flv" 每帧自带长度，读够就交（flv.FlvSplitter）；发给 iPad 的内容不变。
+# 封装还影响 ffmpeg 补不补帧，见 sync_args。
+CONTAINERS = ("h264", "flv")
+CONTAINER = "h264"
+
+
 def path_color(capture=None):
     """这条截屏路径的 (色彩矩阵, 范围)，填进画面配置消息。"""
     return CAPTURES[CAPTURE if capture is None else capture].color
@@ -81,9 +89,14 @@
     return ["-fflags", "nobuffer", *c.pre, "-f", "lavfi", "-i", graph]
 
 
-def sync_args(capture):
-    """这条路径的帧同步参数（输出选项，放在 -c:v 之前）；用 ffmpeg 默认时是空表。"""
-    mode = CAPTURES[capture].fps_mode
+def sync_args(capture, container="h264"):
+    """这条路径的帧同步参数（输出选项，放在 -c:v 之前）；用 ffmpeg 默认时是空表。
+
+    路径自己没指定时，裸码流不写（ffmpeg 对它默认按固定帧率补帧）；FLV 要显式写 cfr：
+    ffmpeg 对 FLV 默认不补帧（同一个输入，-f h264 出 119 帧其中 59 帧是补的，-f flv 只出 60 帧），
+    不写的话 cpu709 这类出不满 60 张的路径一换封装，iPad 收到的帧数就掉一半。
+    """
+    mode = CAPTURES[capture].fps_mode or ("cfr" if container == "flv" else None)
     return ["-fps_mode", mode] if mode else []
 
 
@@ -95,23 +108,32 @@
     return "format=bgra,hwupload," + tail   # 显卡内的路径：文件输入先上传成显卡帧（要配这条路径的 pre 参数）
 
 
-def encode_args(bitrate_m=15, enc_args=None, capture=None):
-    """编码器那一段的命令行参数（从 -c:v 到 -f h264，不含输出），截屏和离线筛选共用。色彩标记跟着截屏路径走。给了 enc_args（或模块默认的 ENC_ARGS 不是 None，现在就是这样）时整段替换码控参数（含 -usage），bitrate_m 不再生效。"""
+def encode_args(bitrate_m=15, enc_args=None, capture=None, container="h264"):
+    """编码器那一段的命令行参数（从 -c:v 到 -f h264，不含输出），截屏和离线筛选共用。色彩标记跟着截屏路径走。给了 enc_args（或模块默认的 ENC_ARGS 不是 None，现在就是这样）时整段替换码控参数（含 -usage），bitrate_m 不再生效。
+
+    container="flv" 时结尾是 -f flv：参数集由 FLV 自己的参数集 tag 带，不再加 dump_extra；
+    离线筛选要的是能直接解码的文件，一直用默认的 "h264"。
+    """
+    if container not in CONTAINERS:
+        raise ValueError(f"不认识的封装 {container!r}")
     enc_args = ENC_ARGS if enc_args is None else enc_args
     if enc_args is None:
         enc_args = ["-usage", "ultralowlatency", "-rc", "cbr", "-b:v", f"{bitrate_m}M", "-maxrate", f"{bitrate_m + 5}M"]
     tag = CAPTURES[CAPTURE if capture is None else capture].tag
-    return ["-c:v", "h264_amf", *enc_args, "-bf", "0", "-g", str(GOP),
-            "-bsf:v", (tag + "," if tag else "") + "dump_extra", "-flush_packets", "1", "-f", "h264"]
+    bsf = ",".join(x for x in (tag, "dump_extra" if container == "h264" else None) if x)
+    # no_duration_filesize：管道不能回头改文件头，不让 FLV 在结束时去补时长和文件大小（否则退出时多一条警告）
+    out = ["-flush_packets", "1", *(["-flvflags", "no_duration_filesize"] if container == "flv" else []), "-f", container]
+    return ["-c:v", "h264_amf", *enc_args, "-bf", "0", "-g", str(GOP), *(["-bsf:v", bsf] if bsf else []), *out]
 
 
-def ffmpeg_cmd(ffmpeg, output_idx, fps=60, bitrate_m=15, capture=None, enc_args=None):
+def ffmpeg_cmd(ffmpeg, output_idx, fps=60, bitrate_m=15, capture=None, enc_args=None, container=None):
     # ddagrab 之后必须 hwdownload：显卡帧直接给 h264_amf 在这个 ffmpeg 上不通（SubmitInput error 18，见 step2-m2-probe.md）
     # 例外是 vpp 路径：显卡帧先过 vpp_amf，出来的是 AMF 自己的帧，h264_amf 收
     # 不指定 capture 时走 CAPTURE（现在是 cpu709）：转色放在 CPU 上，不和浏览器、桌面合成抢显卡，放视频时不掉帧
     capture = CAPTURE if capture is None else capture
+    container = CONTAINER if container is None else container
     return [ffmpeg, "-hide_banner", "-loglevel", "error", *capture_args(capture, output_idx, fps),
-            *sync_args(capture), *encode_args(bitrate_m, enc_args, capture), "pipe:1"]
+            *sync_args(capture, container), *encode_args(bitrate_m, enc_args, capture, container), "pipe:1"]
 
 
 def parse_resolution(log):
@@ -264,7 +286,8 @@
     def __init__(self, cmd):
         self._p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    bufsize=0, creationflags=_NO_WINDOW)
-        self._splitter = AccessUnitSplitter()
+        # 命令以 -f flv <输出> 结尾就按 FLV 拆帧，否则按裸 Annex-B；两种拆出来的都是 Annex-B 的一帧
+        self._splitter = FlvSplitter() if list(cmd[-3:-1]) == ["-f", "flv"] else AccessUnitSplitter()
         self._err = collections.deque(maxlen=50)
         threading.Thread(target=self._drain_stderr, daemon=True).start()
 
@@ -291,7 +314,12 @@
             if not chunk:
                 yield from self._splitter.flush()
                 return
-            yield from self._splitter.feed(chunk)
+            try:
+                frames = self._splitter.feed(chunk)
+            except FlvError as e:  # 流对不上：当作画面源结束（原因进错误输出的末尾），由会话照「自行结束」重来
+                self._err.append(f"ffmpeg 的输出不是预期的 FLV：{e}")
+                return
+            yield from frames
 
     def close(self):
         try:
```

```diff
diff --git a/pc/usbscreen/__main__.py b/pc/usbscreen/__main__.py
--- a/pc/usbscreen/__main__.py
+++ b/pc/usbscreen/__main__.py
@@ -85,6 +85,7 @@
     mode = video.MODES[getattr(a, "mode", "smooth")]
     capture = getattr(a, "capture", None) or video.CAPTURE
     enc_args = shlex.split(a.enc_args) if getattr(a, "enc_args", None) else None
+    container = getattr(a, "container", None) or video.CONTAINER
     width, height = mode.width, mode.height
     switch = getattr(a, "switch", False)  # 只有真正要推画面的子命令才改显示模式
 
@@ -133,8 +134,10 @@
     if replay is None:
         log(f"虚拟屏 ddagrab output_idx={out}，桌面矩形 {rect}")
         log(f"模式 {mode.name}：{width}x{height}，{mode.fps} 帧，截屏路径 {capture}，"
-            f"编码参数 {' '.join(enc_args) if enc_args else '默认'}，色彩 {video.path_color(capture)}{_scale_note(mode, rect)}")
-        video_cmd = lambda fps: video.ffmpeg_cmd(a.ffmpeg, out, fps=fps, capture=capture, enc_args=enc_args)
+            f"编码参数 {' '.join(enc_args) if enc_args else '默认'}，色彩 {video.path_color(capture)}"
+            f"{_scale_note(mode, rect)}，封装 {container}")
+        video_cmd = lambda fps: video.ffmpeg_cmd(a.ffmpeg, out, fps=fps, capture=capture, enc_args=enc_args,
+                                                 container=container)
         extra = {"fps_top": mode.fps, "color": video.path_color(capture)}  # 回退可能改了 mode，循环之后再取
     else:
         video_cmd = lambda fps: fps  # 回放：「命令」就是帧率，交给 FileSource
@@ -320,6 +323,8 @@
     ap.add_argument("--keep-display", action="store_true", help="不切换虚拟屏的分辨率、也不改它的缩放（分辨率不对就等着）")
     ap.add_argument("--capture", choices=sorted(video.CAPTURES), help="截屏到编码器的路径（实验用，默认见 video.CAPTURE）")
     ap.add_argument("--enc-args", help='替换默认编码参数（实验用），例如 "-usage ultralowlatency -rc cbr -b:v 15M -maxrate 20M"；默认见 video.ENC_ARGS')
+    ap.add_argument("--container", choices=list(video.CONTAINERS),
+                    help="ffmpeg 输出的封装（实验用，默认见 video.CONTAINER）：h264 是裸码流，flv 每帧带长度、不用等下一帧")
     ap.add_argument("--scale", type=int, help="measure chart：虚拟屏的 Windows 缩放百分比（不写就读系统当前值）")
     ap.add_argument("--flips", type=int, default=200, help="measure latency：要配成多少次翻转")
     ap.add_argument("--dump-dir", default="decode-dumps", help="iPad 报解码错误时，出错前 2 秒的码流存到这里")
```

- [ ] **Step 4: 全量测试**

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 417 tests`，`OK (skipped=10)`
Run（Windows）: 同上
Expected: `Ran 417 tests`，`OK`

- [ ] **Step 5: 提交**

Run: `git add pc/usbscreen/flv.py pc/usbscreen/video.py pc/usbscreen/__main__.py pc/tests/test_flv.py pc/tests/test_video_cmd.py pc/tests/test_video_source.py pc/tests/test_main_supervise.py`
Run: `git commit -m "PC: optional FLV container so each frame is handed over when its last byte arrives" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 4: 心跳往返拆成两程；解释器切换间隔可调；汇总认新键

**Files:**
- Modify: `pc/usbscreen/control.py`
- Modify: `pc/usbscreen/measure.py`
- Modify: `pc/usbscreen/__main__.py`
- Modify: `pc/tests/test_control.py`
- Modify: `pc/tests/test_measure.py`
- Modify: `pc/tests/test_main_supervise.py`

**Interfaces:**
- Consumes: `ControlChannel._dispatch` 里处理心跳应答的那段；`measure.summarize_log` / `LABELS`；任务 3 之后的 `__main__.py`。
- Produces:
  - 每次计入往返的心跳应答，`PC {...}` 里除 `rtt_ms` 外多两个数：`rtt_up_ms`（电脑发出 → iPad 收到）、`rtt_down_ms`（其余）；两者之和等于 `rtt_ms`。
  - `summarize_log` 新增键：`rtt_up_ms_p50` / `_p99`、`rtt_down_ms_p50` / `_p99`、`pong_us_max`、`tick_ms_max`、`tick_ms_over8_seconds`、`present_lead_ms_median`、`display`、`stall_per_10min`。旧日志里没有的给 `None`。已有的键不动。
  - `__main__.SWITCH_MS = None`、`apply_switch_interval(ms)`、命令行 `--switch-ms`（0.1～100）。`summarize`、`offline` 不受影响。
- iPad 端的四个统计键（`pong_us_max`、`tick_ms_max`、`present_lead_ms`、`display`）由任务 6、7 产出；这里只管读。

- [ ] **Step 1: 改测试（先红）**

```diff
diff --git a/pc/tests/test_control.py b/pc/tests/test_control.py
--- a/pc/tests/test_control.py
+++ b/pc/tests/test_control.py
@@ -120,6 +120,26 @@
         self.assertEqual(len(self.stats.take()["rtt_ms"]), 1)
         self.assertGreaterEqual(len(self.seconds), 2)
 
+    def test_round_trip_is_split_into_up_and_down_legs(self):
+        self.ch.PING_INTERVAL = 60
+        self.start()
+        seq, t = p.unpack(p.PING, read_msgs(self.ipad, 1)[0][1])
+        self.ipad.sendall(p.pack(p.PONG, seq, t, t + 7_000_000))          # 第一条立刻回：对时偏移由它定，两程各半
+        time.sleep(0.2)
+        self.ch.ping()
+        seq, t = p.unpack(p.PING, read_msgs(self.ipad, 1)[0][1])
+        time.sleep(0.15)                                                   # iPad「收到」得很快，应答却晚了 150 ms 才回
+        self.ipad.sendall(p.pack(p.PONG, seq, t, t + 7_000_000 + 1000))
+        time.sleep(0.2)
+        d = self.stats.take()
+        rtt, up, down = d["rtt_ms"], d["rtt_up_ms"], d["rtt_down_ms"]
+        self.assertEqual((len(rtt), len(up), len(down)), (2, 2, 2))
+        for r, u, dn in zip(rtt, up, down):
+            self.assertAlmostEqual(u + dn, r, delta=0.02)                  # 两程加起来就是往返
+        self.assertAlmostEqual(up[0], rtt[0] / 2, delta=0.02)
+        self.assertLess(up[1], 20)                                         # 慢的那条：慢在下行
+        self.assertGreater(down[1], 130)
+
     def test_ping_callback_and_rtt_skip(self):
         self.ch.PING_INTERVAL = 60
         self.start()
```

```diff
diff --git a/pc/tests/test_measure.py b/pc/tests/test_measure.py
--- a/pc/tests/test_measure.py
+++ b/pc/tests/test_measure.py
@@ -157,6 +157,29 @@
         self.assertIsNone(s["queue_avg_median"])
         self.assertIn("排队超深丢掉的帧数: None", measure.format_summary(s))
 
+    def test_m3_fields_rtt_legs_ipad_timings_display_and_stall_rate(self):
+        lines = ['10:00:01.000 PC {"rtt_ms": [2.0, 9.0], "rtt_up_ms": [1.0, 1.5], "rtt_down_ms": [1.0, 7.5]}',
+                 "10:00:01.100 iPad {'ticks1': 60, 'gap_max': 0, 'pong_us_max': 120, 'tick_ms_max': 2.5, 'display': 'layer/2', 'present_lead_ms': 15.9}",
+                 "10:00:02.100 iPad {'ticks1': 57, 'ticks0': 3, 'gap_max': 3, 'pong_us_max': 900, 'tick_ms_max': 9.25, 'display': 'layer/2'}",
+                 "10:00:03.100 iPad {'ticks1': 60, 'gap_max': 1, 'pong_us_max': 80, 'tick_ms_max': 1.0, 'display': 'metal/1', 'present_lead_ms': 16.3}"]
+        s = measure.summarize_log(lines)
+        self.assertEqual((s["rtt_up_ms_p50"], s["rtt_up_ms_p99"], s["rtt_down_ms_p50"], s["rtt_down_ms_p99"]), (1.0, 1.5, 1.0, 7.5))
+        self.assertEqual((s["pong_us_max"], s["tick_ms_max"], s["tick_ms_over8_seconds"]), (900, 9.25, 1))
+        self.assertEqual(s["display"], "layer/2、metal/1")
+        self.assertEqual(s["present_lead_ms_median"], 16.1)                         # 两秒有这一项：15.9、16.3 的中位
+        self.assertEqual((s["stall_seconds"], s["stall_per_10min"]), (1, 200.0))    # 3 秒里 1 秒 → 每 10 分钟 200 秒
+        text = measure.format_summary(s)
+        self.assertIn("心跳下行（iPad→电脑）ms 99%: 7.5", text)
+        self.assertIn("iPad 的显示方式/排队深度（统计里报的）: layer/2、metal/1", text)
+        self.assertIn("同上，折算成每 10 分钟的秒数: 200.0", text)
+
+    def test_old_log_without_m3_fields_gives_none(self):
+        s = measure.summarize_log(M1_LOG.splitlines())
+        for key in ("rtt_up_ms_p99", "rtt_down_ms_p99", "pong_us_max", "tick_ms_max", "tick_ms_over8_seconds", "display",
+                    "present_lead_ms_median"):
+            self.assertIsNone(s[key], key)
+        self.assertIsNone(measure.summarize_log([])["stall_per_10min"])
+
     def test_stall_second_counts_gap_of_exactly_three(self):
         lines = [f"10:00:0{i}.000 iPad {{'gap_max': {g}, 'ticks1': 60}}" for i, g in enumerate([2, 3, 4], 1)]
         self.assertEqual(measure.summarize_log(lines)["stall_seconds"], 2)
```

```diff
diff --git a/pc/tests/test_main_supervise.py b/pc/tests/test_main_supervise.py
--- a/pc/tests/test_main_supervise.py
+++ b/pc/tests/test_main_supervise.py
@@ -523,6 +523,44 @@
         self.assertTrue(any("找不到 1600x1200 的虚拟屏" in l for l in logs), logs)
 
 
+class SwitchIntervalTest(unittest.TestCase):
+    """解释器线程切换间隔：命令行给了用命令行的，没给用模块默认值，都没有就不动。"""
+
+    def run_main(self, argv):
+        logs, seen = [], []
+        with mock.patch.object(sys, "setswitchinterval", seen.append), mock.patch.object(m, "reconfigure_output"), \
+                mock.patch.object(m, "log", logs.append), mock.patch.object(m, "supervise", lambda a: None), \
+                contextlib.redirect_stderr(io.StringIO()):
+            m.main(argv)
+        return seen, logs
+
+    def test_default_leaves_the_interpreter_alone(self):
+        self.assertEqual(self.run_main(["run"]), ([], []))
+
+    def test_command_line_value_is_applied_in_seconds_and_logged(self):
+        seen, logs = self.run_main(["run", "--switch-ms", "1"])
+        self.assertEqual(seen, [0.001])
+        self.assertEqual(logs, ["解释器线程切换间隔 1 ms"])
+
+    def test_module_default_applies_when_the_flag_is_absent_and_the_flag_wins(self):
+        with mock.patch.object(m, "SWITCH_MS", 0.5):
+            self.assertEqual(self.run_main(["run"])[0], [0.0005])
+            self.assertEqual(self.run_main(["run", "--switch-ms", "2"])[0], [0.002])
+
+    def test_out_of_range_is_a_usage_error(self):
+        for bad in ("0", "0.05", "101"):
+            with self.subTest(bad), self.assertRaises(SystemExit):
+                self.run_main(["run", "--switch-ms", bad])
+
+    def test_summarize_does_not_touch_it(self):
+        seen = []
+        with mock.patch.object(sys, "setswitchinterval", seen.append), mock.patch.object(m, "reconfigure_output"), \
+                mock.patch.object(m, "SWITCH_MS", 1), mock.patch("builtins.open", mock.mock_open(read_data="")), \
+                contextlib.redirect_stdout(io.StringIO()):
+            m.main(["summarize", "x.log"])
+        self.assertEqual(seen, [])
+
+
 class LogFormatTest(unittest.TestCase):
     def test_log_line_has_millisecond_timestamp(self):
         out = io.StringIO()
```

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 425 tests`，`FAILED (errors=6, skipped=10)`。

- [ ] **Step 2: 实现**

```diff
diff --git a/pc/usbscreen/control.py b/pc/usbscreen/control.py
--- a/pc/usbscreen/control.py
+++ b/pc/usbscreen/control.py
@@ -187,6 +187,12 @@
                     rtt = self.clock.on_pong(t, t_rx, now_us())
                     if rtt is not None:
                         self.stats.add("rtt_ms", round(rtt / 1000, 2))
+                        # 把往返拆成两段，看慢的是哪一程。上行 = 电脑发出 → iPad 收到（iPad 的时刻按对时偏移换回电脑时钟），
+                        # 下行 = 其余（iPad 发应答、USB、电脑读线程轮到）。偏移取自最近 10 次里往返最短的那次，
+                        # 那一次按两程各半算；所以单看一条不准，看的是慢的那些条偏在哪一程
+                        up = t_rx - self.clock.offset_us - t
+                        self.stats.add("rtt_up_ms", round(up / 1000, 2))
+                        self.stats.add("rtt_down_ms", round((rtt - up) / 1000, 2))
                 cb = self._watch.pop(seq, None)
                 if cb is not None:
                     cb()
```

```diff
diff --git a/pc/usbscreen/measure.py b/pc/usbscreen/measure.py
--- a/pc/usbscreen/measure.py
+++ b/pc/usbscreen/measure.py
@@ -83,6 +83,8 @@
     size, send, hook = pc.get("bytes", []), pc.get("send_ms", []), [v for v in pc.get("hook_ms", []) if v <= HOOK_MS_MAX_VALID]
     cb = pc.get("hook_cb_us", [])
     rtt, o2p, unacked, events = pc.get("rtt_ms", []), pc.get("out2present_ms", []), pc.get("unacked", []), pc.get("events", [])
+    up, down = pc.get("rtt_up_ms", []), pc.get("rtt_down_ms", [])
+    shown = [d["display"] for d in ipad if isinstance(d.get("display"), str)]
     t0, t1, t2, gap = col("ticks0"), col("ticks1"), col("ticks2p"), col("gap_max")
     ticks = sum(t0) + sum(t1) + sum(t2)
     step2, modes = col("ticks_step2"), pc.get("modes", [])
@@ -90,6 +92,17 @@
     return {
         "rtt_n": len(rtt), "rtt_ms_p50": percentile(rtt, 50), "rtt_ms_p99": percentile(rtt, 99),
         "rtt_ms_max": max(rtt) if rtt else None,
+        # 往返拆成两程（里程碑 3 起电脑端才记；旧日志里没有，给 None）
+        "rtt_up_ms_p50": percentile(up, 50), "rtt_up_ms_p99": percentile(up, 99),
+        "rtt_down_ms_p50": percentile(down, 50), "rtt_down_ms_p99": percentile(down, 99),
+        # iPad 自己量的两项（里程碑 3 的 App 才报）：发一条心跳应答最长花多久、主线程一个刷新周期里最长忙多久
+        "pong_us_max": max(col("pong_us_max"), default=None),
+        "tick_ms_max": max(col("tick_ms_max"), default=None),
+        "tick_ms_over8_seconds": sum(1 for v in col("tick_ms_max") if v > 8) if col("tick_ms_max") else None,
+        # 里程碑 3 的 App 起，帧回报里的「提交显示」时刻是目标显示时刻（下一个刷新时刻），不再是交给图层的那一刻；
+        # 这一项是两者之差。要和旧口径（里程碑 1、2 的数字）比：旧口径 ≈ 新口径 − 这一项
+        "present_lead_ms_median": statistics.median(col("present_lead_ms")) if col("present_lead_ms") else None,
+        "display": "、".join(dict.fromkeys(shown)) if shown else None,
         "out2present_ms_p50": percentile(o2p, 50), "out2present_ms_p95": percentile(o2p, 95),
         "out2present_ms_p99": percentile(o2p, 99),
         "unacked_max": max(unacked) if unacked else None,
@@ -103,6 +116,8 @@
         "mode": "、".join(dict.fromkeys(modes)) if modes else None,
         "ticks0": sum(t0), "ticks2p": sum(t2),
         "gap_max": max(gap) if gap else None, "stall_seconds": sum(1 for v in gap if v >= 3),
+        # 折算成每 10 分钟几秒，长短不一的测量之间才好比（验收线是 10 分钟 ≤ 1）
+        "stall_per_10min": round(sum(1 for v in gap if v >= 3) * 600 / len(ipad), 2) if ipad else None,
         "inflight_max": max(col("inflight_max"), default=None),
         # 按刷新节拍显示之后才有这两个键；旧日志里没有，给 None
         "queue_max": max(col("queue_max"), default=None),
@@ -134,7 +149,7 @@
 
 
 LABELS = [
-    ("mode", "模式（日志里出现过的）"),
+    ("mode", "模式（日志里出现过的）"), ("display", "iPad 的显示方式/排队深度（统计里报的）"),
     ("lines_read", "读到的日志行数"), ("lines_bad", "格式不对被跳过的统计行"), ("ipad_seconds", "iPad 统计的秒数"),
     ("fps_median", "解码帧率中位"), ("fps_min", "解码帧率最低"), ("fps_below_58", "帧率低于 58 的秒数"),
     ("fps_below_28", "帧率低于 28 的秒数（30 帧模式看这项）"),
@@ -151,13 +166,20 @@
     ("hook_cb_us_p99", "钩子回调自身耗时 µs 99%"), ("hook_cb_us_max", "钩子回调自身耗时 µs 最大"),
     ("rtt_n", "心跳往返样本数"), ("rtt_ms_p50", "心跳往返 ms 中位"), ("rtt_ms_p99", "心跳往返 ms 99%"),
     ("rtt_ms_max", "心跳往返 ms 最大"),
+    ("rtt_up_ms_p50", "心跳上行（电脑→iPad）ms 中位"), ("rtt_up_ms_p99", "心跳上行（电脑→iPad）ms 99%"),
+    ("rtt_down_ms_p50", "心跳下行（iPad→电脑）ms 中位"), ("rtt_down_ms_p99", "心跳下行（iPad→电脑）ms 99%"),
+    ("pong_us_max", "iPad 发心跳应答耗时 µs 最大"), ("tick_ms_max", "iPad 主线程单个刷新周期耗时 ms 最大"),
+    ("tick_ms_over8_seconds", "iPad 主线程单个周期耗时超过 8 ms 的秒数"),
     ("out2present_ms_p50", "编码输出→提交显示 ms 中位"), ("out2present_ms_p95", "编码输出→提交显示 ms 95%"),
-    ("out2present_ms_p99", "编码输出→提交显示 ms 99%"), ("unacked_max", "未确认帧数 最大"),
+    ("out2present_ms_p99", "编码输出→提交显示 ms 99%"),
+    ("present_lead_ms_median", "交给图层→目标显示时刻 ms（各秒均值的中位；有这一项时上面三项算到目标显示时刻）"),
+    ("unacked_max", "未确认帧数 最大"),
     ("realigns", "重新对齐次数"), ("keyframe_requests", "iPad 要完整帧次数"),
     ("one_frame_tick_ratio", "恰好一帧新画面的刷新周期占比"),
     ("two_tick_ratio", "每两个刷新周期恰好一帧的占比（30 帧模式看这项）"), ("ticks0", "没有新帧的刷新周期数"),
     ("ticks2p", "有两帧以上新帧的刷新周期数"), ("gap_max", "连续没有新帧的最长周期数"),
-    ("stall_seconds", "出现 ≥3 个周期没有新帧的秒数"), ("inflight_max", "在解码中的帧数 最大"),
+    ("stall_seconds", "出现 ≥3 个周期没有新帧的秒数"), ("stall_per_10min", "同上，折算成每 10 分钟的秒数"),
+    ("inflight_max", "在解码中的帧数 最大"),
     ("queue_max", "等待显示的帧数 最大"), ("late_drop", "排队超深丢掉的帧数"),
     ("queue_avg_median", "排队深度均值（各秒中位）"),
     ("cursor_ms_p50_median", "光标带内延迟 ms 中位（各秒中位的中位）"),
```

```diff
diff --git a/pc/usbscreen/__main__.py b/pc/usbscreen/__main__.py
--- a/pc/usbscreen/__main__.py
+++ b/pc/usbscreen/__main__.py
@@ -298,6 +298,19 @@
 
 
 DEFAULT_MODE = "smooth"  # 使用者选定过渡方案后改这里（里程碑 2 任务 15）
+# 解释器在线程之间切换的间隔（毫秒）。None 是 Python 默认的 5 ms：控制读线程、鼠标钩子回调要等别的线程让出解释器锁，
+# 最坏等满这么久。规格 6.2 的实验项；实测结论和取值见 docs/notes/step2-m3-experiments.md
+SWITCH_MS = None
+
+
+def apply_switch_interval(ms):
+    """把解释器的线程切换间隔设成 ms 毫秒（None 时用 SWITCH_MS，再是 None 就不动）。返回实际设的值或 None。"""
+    ms = SWITCH_MS if ms is None else ms
+    if ms is None:
+        return None
+    sys.setswitchinterval(ms / 1000)
+    log(f"解释器线程切换间隔 {ms:g} ms")
+    return ms
 
 
 def main(argv=None):
@@ -325,6 +338,8 @@
     ap.add_argument("--enc-args", help='替换默认编码参数（实验用），例如 "-usage ultralowlatency -rc cbr -b:v 15M -maxrate 20M"；默认见 video.ENC_ARGS')
     ap.add_argument("--container", choices=list(video.CONTAINERS),
                     help="ffmpeg 输出的封装（实验用，默认见 video.CONTAINER）：h264 是裸码流，flv 每帧带长度、不用等下一帧")
+    ap.add_argument("--switch-ms", type=float,
+                    help="解释器线程切换间隔，毫秒（实验用，0.1～100；不写用 SWITCH_MS，再没有就是 Python 默认的 5）")
     ap.add_argument("--scale", type=int, help="measure chart：虚拟屏的 Windows 缩放百分比（不写就读系统当前值）")
     ap.add_argument("--flips", type=int, default=200, help="measure latency：要配成多少次翻转")
     ap.add_argument("--dump-dir", default="decode-dumps", help="iPad 报解码错误时，出错前 2 秒的码流存到这里")
@@ -355,6 +370,9 @@
         offline.screen(a.ffmpeg, ffprobe, a.ref, a.out, a.fps, size, capture, matrix, full, names=names)
         return
     a.switch = not a.keep_display
+    if a.switch_ms is not None and not 0.1 <= a.switch_ms <= 100:
+        ap.error("--switch-ms 在 0.1～100 之间")
+    apply_switch_interval(a.switch_ms)
     if a.command == "measure" and a.arg == "replay":
         return replay(a, ap)
     if a.command == "run":
```

- [ ] **Step 3: 全量测试**

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 425 tests`，`OK (skipped=10)`
Run（Windows）: 同上
Expected: `Ran 425 tests`，`OK`

- [ ] **Step 4: 提交**

Run: `git add pc/usbscreen/control.py pc/usbscreen/measure.py pc/usbscreen/__main__.py pc/tests/test_control.py pc/tests/test_measure.py pc/tests/test_main_supervise.py`
Run: `git commit -m "PC: split heartbeat round trip into up and down legs; --switch-ms; summary reads the M3 keys" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 5: 显示方式的选项进握手（电脑端和共用样例）

**Files:**
- Modify: `shared/protocol-v2-vectors.json`
- Modify: `pc/usbscreen/protocol.py`
- Modify: `pc/usbscreen/control.py`
- Modify: `pc/usbscreen/session.py`
- Modify: `pc/usbscreen/__main__.py`
- Modify: `pc/tests/test_protocol_v2.py`
- Modify: `pc/tests/test_control.py`
- Modify: `pc/tests/test_session.py`
- Modify: `pc/tests/test_main_supervise.py`

**Interfaces:**
- Consumes: `control.handshake`、`session.run_session`、`supervise` 里拼 `extra` 的那段。
- Produces:
  - `protocol.DISPLAYS = ("immediate", "layer", "timed", "contents", "metal")`、`protocol.QUEUES = (1, 2)`。
  - `control.handshake(…, extra=None)`：`extra` 并进本端握手，不能盖掉固定的五个字段。
  - `session.run_session(…, hello_extra=None)`：只进控制连接的握手，画面连接的不带。
  - 命令行 `--display`、`--queue`；给了才带，并记一行 `显示方式 …，排队 …（…）`。
  - 样例 `hello_display`（`"display": "metal", "queue": 1`），样例数 24 → 25。任务 6 的 Swift 测试里也写死 25。
- **本任务提交后不推送**：样例数变了，iPad 端的测试要到任务 6 才跟上；任务 6 推送时两边一起过 CI。

- [ ] **Step 1: 加样例、改测试（先红）**

`shared/protocol-v2-vectors.json`：在最后一条后面加一条（上一条的行尾补逗号）。

```diff
diff --git a/shared/protocol-v2-vectors.json b/shared/protocol-v2-vectors.json
--- a/shared/protocol-v2-vectors.json
+++ b/shared/protocol-v2-vectors.json
@@ -22,5 +22,6 @@
   {"name": "hello_ipad", "type": 8, "hex": "080000008d7b2270726f746f636f6c223a322c22726f6c65223a22636f6e74726f6c222c2273657373696f6e223a2239663361356330323131616137376530222c226275696c64223a22312e30222c226d6f64656c223a2269506164342c31222c226f73223a2231322e352e37222c2273637265656e223a5b323034382c313533365d2c226665617475726573223a5b5d7d", "fields": {"protocol": 2, "role": "control", "session": "9f3a5c0211aa77e0", "build": "1.0", "model": "iPad4,1", "os": "12.5.7", "screen": [2048, 1536], "features": []}},
   {"name": "hello_video", "type": 8, "hex": "080000008b7b2270726f746f636f6c223a322c22726f6c65223a22766964656f222c2273657373696f6e223a2239663361356330323131616137376530222c226275696c64223a22312e30222c226d6f64656c223a2269506164342c31222c226f73223a2231322e352e37222c2273637265656e223a5b323034382c313533365d2c226665617475726573223a5b5d7d", "fields": {"protocol": 2, "role": "video", "session": "9f3a5c0211aa77e0", "build": "1.0", "model": "iPad4,1", "os": "12.5.7", "screen": [2048, 1536], "features": []}},
   {"name": "readback", "type": 14, "hex": "0e0000001c0200030000010201000a00140004000210eb10ebeb10eb1080805af0", "fields": {"mode": 2, "epoch": 3, "seq": 258, "format": 1, "x": 10, "y": 20, "w": 4, "h": 2, "pixels": "10eb10ebeb10eb1080805af0"}},
-  {"name": "readback_full_range_corner", "type": 14, "hex": "0e00000016028001800000010207fe05fe00020002ff00ff008080", "fields": {"mode": 2, "epoch": 32769, "seq": 2147483649, "format": 2, "x": 2046, "y": 1534, "w": 2, "h": 2, "pixels": "ff00ff008080"}}
+  {"name": "readback_full_range_corner", "type": 14, "hex": "0e00000016028001800000010207fe05fe00020002ff00ff008080", "fields": {"mode": 2, "epoch": 32769, "seq": 2147483649, "format": 2, "x": 2046, "y": 1534, "w": 2, "h": 2, "pixels": "ff00ff008080"}},
+  {"name": "hello_display", "type": 8, "hex": "08000000747b2270726f746f636f6c223a322c22726f6c65223a22636f6e74726f6c222c2273657373696f6e223a2239663361356330323131616137376530222c226275696c64223a22646576222c226665617475726573223a5b5d2c22646973706c6179223a226d6574616c222c227175657565223a317d", "fields": {"protocol": 2, "role": "control", "session": "9f3a5c0211aa77e0", "build": "dev", "features": [], "display": "metal", "queue": 1}}
 ]
```

```diff
diff --git a/pc/tests/test_protocol_v2.py b/pc/tests/test_protocol_v2.py
--- a/pc/tests/test_protocol_v2.py
+++ b/pc/tests/test_protocol_v2.py
@@ -48,7 +48,7 @@
 
 class VectorTest(unittest.TestCase):
     def test_every_vector_encodes_to_the_shared_bytes(self):
-        self.assertEqual(len(VECTORS), 24)
+        self.assertEqual(len(VECTORS), 25)
         for name, v in VECTORS.items():
             with self.subTest(name):
                 msg = build(name, v["fields"])
@@ -65,6 +65,11 @@
         self.assertEqual(p.unpack(p.KEYFRAME, self.payload("keyframe")), (1, -12909, 3))
         self.assertEqual(p.unpack(p.CURSOR, self.payload("cursor")), (0.25, 0.5, 1, VECTORS["cursor"]["fields"]["t"]))
         self.assertEqual(p.unpack_hello(self.payload("hello")), VECTORS["hello"]["fields"])
+        shown = p.unpack_hello(self.payload("hello_display"))                 # 显示选项：握手里的两个可选字段
+        self.assertEqual((shown["display"], shown["queue"]), ("metal", 1))
+        self.assertIn(shown["display"], p.DISPLAYS)
+        self.assertIn(shown["queue"], p.QUEUES)
+        self.assertEqual((p.DISPLAYS, p.QUEUES), (("immediate", "layer", "timed", "contents", "metal"), (1, 2)))
         self.assertEqual(p.unpack_bye(self.payload("bye")), (2, "被新会话顶掉"))
         self.assertEqual(p.unpack_measure(self.payload("measure_luma_on")), (1, None))
         self.assertEqual(p.unpack_measure(self.payload("measure_rect")), (2, (10, 20, 300, 400)))
```

```diff
diff --git a/pc/tests/test_control.py b/pc/tests/test_control.py
--- a/pc/tests/test_control.py
+++ b/pc/tests/test_control.py
@@ -42,6 +42,14 @@
         self.assertEqual(p.unpack_hello(payload), {"protocol": 2, "role": "control", "session": "00112233aabbccdd",
                                                    "build": "dev", "features": []})
 
+    def test_extra_fields_ride_along_but_cannot_override_the_fixed_ones(self):
+        self.ipad.sendall(p.pack_hello(IPAD_HELLO))
+        control.handshake(self.pc, p.ROLE_CONTROL, "s1", "dev", extra={"display": "metal", "queue": 1, "role": "video",
+                                                                       "protocol": 9})
+        (_, payload), = read_msgs(self.ipad, 1)
+        self.assertEqual(p.unpack_hello(payload), {"protocol": 2, "role": "control", "session": "s1", "build": "dev",
+                                                   "features": [], "display": "metal", "queue": 1})
+
     def test_old_app_without_hello_times_out(self):
         t0 = time.time()
         with self.assertRaises(control.HelloTimeout):
```

```diff
diff --git a/pc/tests/test_session.py b/pc/tests/test_session.py
--- a/pc/tests/test_session.py
+++ b/pc/tests/test_session.py
@@ -246,6 +246,15 @@
         d = json.loads(line[3:])
         self.assertTrue({"bytes", "send_ms", "unacked"} <= set(d), d)
 
+    def test_hello_extra_goes_into_the_control_hello_but_not_the_video_one(self):
+        self.start(hello_extra={"display": "metal", "queue": 1})
+        self.ipad.wait("control", 1)
+        self.ipad.wait("video", 1)
+        ctl_hello, video_hello = self.ipad.hellos[0], self.ipad.hellos[1]
+        self.assertEqual((ctl_hello["display"], ctl_hello["queue"]), ("metal", 1))
+        self.assertNotIn("display", video_hello)
+        self.assertNotIn("queue", video_hello)
+
     def test_active_age_from_hello_is_logged(self):
         self.ipad.hello_extra = {"active_ms": 180}
         self.start()
```

```diff
diff --git a/pc/tests/test_main_supervise.py b/pc/tests/test_main_supervise.py
--- a/pc/tests/test_main_supervise.py
+++ b/pc/tests/test_main_supervise.py
@@ -291,6 +291,21 @@
             self.go()
         self.assertEqual(self.calls[0][2][-3:], ["-f", "flv", "pipe:1"])
 
+    def test_display_options_go_into_the_control_hello_only_when_given(self):
+        self.go()
+        self.assertNotIn("hello_extra", self.calls[0][1])                          # 不给：握手不带，iPad 用自己的默认
+        self.assertFalse(any("显示方式" in l for l in self.logs))
+        self.setUp()
+        self.a.display, self.a.queue = "metal", 1
+        self.go()
+        self.assertEqual(self.calls[0][1]["hello_extra"], {"display": "metal", "queue": 1})
+        self.assertTrue(any(l.startswith("显示方式 metal，排队 1") for l in self.logs), self.logs)
+        self.setUp()
+        self.a.display, self.a.queue = None, 2                                     # 只给一个也行
+        self.go()
+        self.assertEqual(self.calls[0][1]["hello_extra"], {"queue": 2})
+        self.assertTrue(any(l.startswith("显示方式 默认，排队 2") for l in self.logs), self.logs)
+
     def test_switch_changes_display_mode_then_looks_up_the_new_rect(self):
         self.a.mode, self.a.switch = "native", True
         order = []
@@ -523,6 +538,26 @@
         self.assertTrue(any("找不到 1600x1200 的虚拟屏" in l for l in logs), logs)
 
 
+class DisplayOptionArgsTest(unittest.TestCase):
+    def parse(self, argv):
+        seen = []
+        with mock.patch.object(m, "reconfigure_output"), mock.patch.object(m, "log", lambda s: None), \
+                mock.patch.object(m, "supervise", seen.append), contextlib.redirect_stderr(io.StringIO()):
+            m.main(argv)
+        return seen[0]
+
+    def test_flags_parse_and_default_to_none(self):
+        a = self.parse(["run"])
+        self.assertEqual((a.display, a.queue, a.container), (None, None, None))
+        a = self.parse(["run", "--display", "timed", "--queue", "2", "--container", "flv"])
+        self.assertEqual((a.display, a.queue, a.container), ("timed", 2, "flv"))
+
+    def test_unknown_values_are_usage_errors(self):
+        for argv in (["run", "--display", "opengl"], ["run", "--queue", "3"], ["run", "--container", "mkv"]):
+            with self.subTest(argv), self.assertRaises(SystemExit):
+                self.parse(argv)
+
+
 class SwitchIntervalTest(unittest.TestCase):
     """解释器线程切换间隔：命令行给了用命令行的，没给用模块默认值，都没有就不动。"""
 
```

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 430 tests`，`FAILED (failures=1, errors=4, skipped=10)`。

- [ ] **Step 2: 实现**

```diff
diff --git a/pc/usbscreen/protocol.py b/pc/usbscreen/protocol.py
--- a/pc/usbscreen/protocol.py
+++ b/pc/usbscreen/protocol.py
@@ -21,6 +21,13 @@
 READBACK_MAX_PIXELS = 1 << 18                   # 一次回传的矩形最多这么多像素（NV12 约 393 KB）
 HELLO_MAX_LEN, HELLO_MAX_DEPTH = 65536, 16      # 握手内容的长度和嵌套上限，与 iPad 端 Wire.helloShapeOK 一致
 FLAG_IDR = 1  # 画面帧 flags 的位 0：完整帧
+# 电脑在控制连接的握手里可以带两个可选字段，告诉 iPad 这次会话怎么显示（规格 8.2；对比实验用，不带就用 iPad 自己的默认）：
+#   display  显示路径：immediate 解完马上交给系统图层；layer 按刷新节拍交给系统图层；timed 同上但帧带显示时刻；
+#            contents 按节拍把解码结果直接设成图层内容；metal 按节拍自己用 Metal 画
+#   queue    按节拍显示时等着显示的帧最多排几帧：1 是只留最新，2 是多垫一帧吸收抖动
+# iPad 不认识的取值按它的默认处理；实际用的是哪种，看它每秒统计里的 display 键（如 "layer/2"）
+DISPLAYS = ("immediate", "layer", "timed", "contents", "metal")
+QUEUES = (1, 2)
 
 _HEADER = struct.Struct(">BI")
 _FIXED = {
```

```diff
diff --git a/pc/usbscreen/control.py b/pc/usbscreen/control.py
--- a/pc/usbscreen/control.py
+++ b/pc/usbscreen/control.py
@@ -25,14 +25,14 @@
         self.remote = remote
 
 
-def handshake(sock, role, session_id, build, timeout=1.0):
-    """连上后先发本端握手，再等对方握手（最多 timeout 秒）。
+def handshake(sock, role, session_id, build, timeout=1.0, extra=None):
+    """连上后先发本端握手，再等对方握手（最多 timeout 秒）。extra：并进本端握手的可选字段（如显示方式），不能盖掉固定的五个。
 
     返回 (对方握手的字典, MessageReader, 握手之后已经收到的消息列表)；调用方接着用这个 reader 读后面的字节。
     等不到抛 HelloTimeout；第一条消息不是握手抛 OldPeer（HelloTimeout 的子类）；握手内容解不开抛 ProtocolError；版本不一致先发「再见」再抛 VersionMismatch。
     """
-    sock.sendall(protocol.pack_hello({"protocol": protocol.VERSION, "role": role, "session": session_id,
-                                      "build": build, "features": []}))
+    hello = {"protocol": protocol.VERSION, "role": role, "session": session_id, "build": build, "features": []}
+    sock.sendall(protocol.pack_hello({**hello, **{k: v for k, v in (extra or {}).items() if k not in hello}}))
     reader, pending = protocol.MessageReader(), []
     deadline = time.monotonic() + timeout
     while not pending:
```

```diff
diff --git a/pc/usbscreen/session.py b/pc/usbscreen/session.py
--- a/pc/usbscreen/session.py
+++ b/pc/usbscreen/session.py
@@ -350,13 +350,14 @@
 
 def run_session(open_conn, video_cmd, rect, log, *, hook=None, source_factory=video.VideoSource,
                 size=(1600, 1200), build="dev", tap=None, probe=None, current_pos=None,
-                fps_top=60, adaptive_fps=True, color=(0, 0)):
+                fps_top=60, adaptive_fps=True, color=(0, 0), hello_extra=None):
     """连上 iPad 跑一次会话，直到控制连接结束。
 
     open_conn()：返回一条连到 iPad 27100 端口的新连接（控制连接和每个世代的画面连接都用它开）。
     video_cmd(fps)：返回 ffmpeg 命令行。
     fps_top：这种模式的最高帧率（smooth、native 都是 60）；adaptive_fps=False 时帧率永远不变（回放实验用）。
     color：画面配置消息里的 (色彩矩阵, 范围)。
+    hello_extra：并进控制连接握手的可选字段（显示方式 display、排队深度 queue）；画面连接的握手不带。
     current_pos(rect)：返回当前鼠标位置 (x, y, 是否在虚拟屏内) 或 None；连上后先发一次，iPad 不用等鼠标动才有光标。
     不给 hook 时它和钩子一起取自 cursor 模块；给了 hook（测试）就只在显式给了 current_pos 时才取。
     返回值："old-app"（iPad 上是没有握手的旧版 App）、"version"（协议版本不一致）、
@@ -365,7 +366,7 @@
     session_id = secrets.token_hex(8)
     sock = open_conn()
     try:
-        hello, reader, pending = control.handshake(sock, protocol.ROLE_CONTROL, session_id, build)
+        hello, reader, pending = control.handshake(sock, protocol.ROLE_CONTROL, session_id, build, extra=hello_extra)
     except control.HelloTimeout:
         _close(sock)
         return "old-app"
```

```diff
diff --git a/pc/usbscreen/__main__.py b/pc/usbscreen/__main__.py
--- a/pc/usbscreen/__main__.py
+++ b/pc/usbscreen/__main__.py
@@ -86,6 +86,9 @@
     capture = getattr(a, "capture", None) or video.CAPTURE
     enc_args = shlex.split(a.enc_args) if getattr(a, "enc_args", None) else None
     container = getattr(a, "container", None) or video.CONTAINER
+    # 显示方式和排队深度：给了才放进握手，不给就由 iPad 用它自己的默认
+    hello_extra = {k: v for k, v in (("display", getattr(a, "display", None)), ("queue", getattr(a, "queue", None)))
+                   if v is not None}
     width, height = mode.width, mode.height
     switch = getattr(a, "switch", False)  # 只有真正要推画面的子命令才改显示模式
 
@@ -141,6 +144,9 @@
         extra = {"fps_top": mode.fps, "color": video.path_color(capture)}  # 回退可能改了 mode，循环之后再取
     else:
         video_cmd = lambda fps: fps  # 回放：「命令」就是帧率，交给 FileSource
+    if hello_extra:
+        extra["hello_extra"] = hello_extra
+        log(f"显示方式 {hello_extra.get('display', '默认')}，排队 {hello_extra.get('queue', '默认')}（握手里告诉 iPad；实际生效的看 iPad 统计里的 display）")
     tap = video.StreamTap(a.dump_dir, record=a.record)
     watcher = usbmux.DeviceWatcher()
     watcher.start()
@@ -314,7 +320,7 @@
 
 
 def main(argv=None):
-    from . import video  # 只用它的两张表（模式、截屏路径）；不碰 Windows 接口
+    from . import protocol, video  # 只用它们的几张表（模式、截屏路径、显示方式）；不碰 Windows 接口
     reconfigure_output()
     ap = argparse.ArgumentParser(prog="usbscreen")
     ap.add_argument("command", choices=["run", "probe", "measure", "summarize", "offline"])
@@ -338,6 +344,11 @@
     ap.add_argument("--enc-args", help='替换默认编码参数（实验用），例如 "-usage ultralowlatency -rc cbr -b:v 15M -maxrate 20M"；默认见 video.ENC_ARGS')
     ap.add_argument("--container", choices=list(video.CONTAINERS),
                     help="ffmpeg 输出的封装（实验用，默认见 video.CONTAINER）：h264 是裸码流，flv 每帧带长度、不用等下一帧")
+    ap.add_argument("--display", choices=list(protocol.DISPLAYS),
+                    help="iPad 怎么显示（对比实验用，不写用 iPad 的默认）：immediate 解完就显示；layer 按刷新节拍；"
+                         "timed 按节拍且帧带显示时刻；contents 直接设图层内容；metal 自己画")
+    ap.add_argument("--queue", type=int, choices=list(protocol.QUEUES),
+                    help="按节拍显示时最多排几帧（对比实验用）：1 只留最新，2 多垫一帧")
     ap.add_argument("--switch-ms", type=float,
                     help="解释器线程切换间隔，毫秒（实验用，0.1～100；不写用 SWITCH_MS，再没有就是 Python 默认的 5）")
     ap.add_argument("--scale", type=int, help="measure chart：虚拟屏的 Windows 缩放百分比（不写就读系统当前值）")
```

- [ ] **Step 3: 全量测试**

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 430 tests`，`OK (skipped=10)`
Run（Windows）: 同上
Expected: `Ran 430 tests`，`OK`

- [ ] **Step 4: 提交（不推送）**

Run: `git add shared/protocol-v2-vectors.json pc/usbscreen/protocol.py pc/usbscreen/control.py pc/usbscreen/session.py pc/usbscreen/__main__.py pc/tests/test_protocol_v2.py pc/tests/test_control.py pc/tests/test_session.py pc/tests/test_main_supervise.py`
Run: `git commit -m "PC: display kind and queue depth ride in the control hello; shared vector hello_display" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 6: iPad 纯逻辑：显示选项、刷新时刻推算、转色系数、两项新统计

**Files:**
- Create: `ios/Core/Sources/USBScreenCore/DisplayOptions.swift`
- Modify: `ios/Core/Sources/USBScreenCore/PacingStats.swift`
- Modify: `ios/Core/Tests/USBScreenCoreTests/CoreTests.swift`

**Interfaces:**
- Consumes: 任务 5 的样例 `hello_display`（样例数 25）；现有的 `Wire.parseHello`、`PacingStats`。
- Produces（任务 7、8 用）:
  - `enum DisplayKind: String, CaseIterable`：`immediate`、`layer`、`timed`、`contents`、`metal`。
  - `struct DisplayOptions: Equatable`：`static let standard`（`layer`、2）、`init(kind:queue:)`（`queue` 收进 1～2）、`init(hello: [String: Any])`、`paced: Bool`、`label: String`。
  - `Vsync.next(after:lastTarget:period:) -> Double`。
  - `YCbCr.shaderParams(bt709:fullRange:lumaWidth:) -> [Float]`（8 个数）、`YCbCr.rgb(y:cb:cr:bt709:fullRange:)`。
  - `PacingStats.tickTook(ms:)`、`PacingStats.presented(leadMs:)`；`take()` 在有样本时多出 `tick_ms_max`、`present_lead_ms`，没样本时不带（已有用例里按键集合断言的地方不受影响）。
- 本任务只动 iPad 端：**实施者不跑电脑端的全量测试**（主控可能正在上机量延迟，Windows 上跑全量会抢 CPU、搅乱数字）。验证靠 CI。
- 这些都不依赖 UIKit，`swift test` 能跑。测试里色彩的码值和期望写计划时用 Python 验算过；Swift 代码没有在本机编译过，以 CI 为准。

- [ ] **Step 1: 改测试**

```diff
diff --git a/ios/Core/Tests/USBScreenCoreTests/CoreTests.swift b/ios/Core/Tests/USBScreenCoreTests/CoreTests.swift
--- a/ios/Core/Tests/USBScreenCoreTests/CoreTests.swift
+++ b/ios/Core/Tests/USBScreenCoreTests/CoreTests.swift
@@ -38,8 +38,8 @@
     }
 
     func testAllVectorsPresent() {
-        XCTAssertEqual(list.count, 24)
-        XCTAssertEqual(vectors.count, 24)
+        XCTAssertEqual(list.count, 25)
+        XCTAssertEqual(vectors.count, 25)
     }
 
     func testHeader() {
@@ -628,6 +628,22 @@
         XCTAssertEqual(w.take()["ticks_step2"] as? Int, 1)
     }
 
+    func testTickTimeAndPresentLeadAreReportedOnlyWhenSampled() {
+        var s = PacingStats()
+        s.tickTook(ms: 1.234); s.tickTook(ms: 9.876); s.tickTook(ms: 0.5)
+        s.presented(leadMs: 16); s.presented(leadMs: 17)
+        let d = s.take()
+        XCTAssertEqual(d["tick_ms_max"] as! Double, 9.88, accuracy: 0.001)
+        XCTAssertEqual(d["present_lead_ms"] as! Double, 16.5, accuracy: 0.001)
+        // 取走就清零；下一秒没记过就没有这两个键
+        let empty = s.take()
+        XCTAssertNil(empty["tick_ms_max"])
+        XCTAssertNil(empty["present_lead_ms"])
+        // 只记了其中一项时只多出那一项
+        s.tickTook(ms: 0)
+        XCTAssertEqual(Set(s.take().keys), ["ticks0", "ticks1", "ticks2p", "gap_max", "inflight_max", "ticks_step2", "tick_ms_max"])
+    }
+
     func testPercentileNearestRank() {
         let v = (1...100).map(Double.init)
         XCTAssertEqual(PacingStats.percentile(v, 50), 50)
@@ -637,6 +653,118 @@
     }
 }
 
+final class DisplayOptionsTests: XCTestCase {
+    func testStandardIsThePacedLayerWithTwoFrameQueue() {
+        XCTAssertEqual(DisplayOptions.standard, DisplayOptions(kind: .layer, queue: 2))
+        XCTAssertEqual(DisplayOptions(hello: [:]), DisplayOptions.standard)   // 旧的电脑端不带这两个字段
+        XCTAssertEqual(DisplayOptions.standard.label, "layer/2")
+        XCTAssertTrue(DisplayOptions.standard.paced)
+    }
+
+    func testEveryKindParsesFromItsNameAndLabelsItself() {
+        XCTAssertEqual(DisplayKind.allCases.map { $0.rawValue }, ["immediate", "layer", "timed", "contents", "metal"])
+        for kind in DisplayKind.allCases {
+            let o = DisplayOptions(hello: ["display": kind.rawValue, "queue": 1])
+            XCTAssertEqual(o, DisplayOptions(kind: kind, queue: 1))
+            XCTAssertEqual(o.paced, kind != .immediate)
+            XCTAssertEqual(o.label, kind == .immediate ? "immediate" : "\(kind.rawValue)/1")
+        }
+    }
+
+    func testEachFieldFallsBackOnItsOwn() {
+        // 一个字段不认识不连累另一个
+        XCTAssertEqual(DisplayOptions(hello: ["display": "opengl", "queue": 1]), DisplayOptions(kind: .layer, queue: 1))
+        XCTAssertEqual(DisplayOptions(hello: ["display": "metal", "queue": 3]), DisplayOptions(kind: .metal, queue: 2))
+        XCTAssertEqual(DisplayOptions(hello: ["display": "metal", "queue": 0]), DisplayOptions(kind: .metal, queue: 2))
+        XCTAssertEqual(DisplayOptions(hello: ["display": 7, "queue": "1"]), DisplayOptions.standard)
+        XCTAssertEqual(DisplayOptions(hello: ["display": "timed", "queue": 1.5]), DisplayOptions(kind: .timed, queue: 2))
+        XCTAssertEqual(DisplayOptions(hello: ["display": NSNull()]), DisplayOptions.standard)
+    }
+
+    func testQueueIsClampedWhenBuiltDirectly() {
+        XCTAssertEqual(DisplayOptions(kind: .layer, queue: 0).queue, 1)
+        XCTAssertEqual(DisplayOptions(kind: .layer, queue: 9).queue, 2)
+    }
+
+    /// 电脑端发来的握手样例（shared/ 里的 hello_display）解出来就是「自己画、只留最新」。
+    func testSharedHelloVectorCarriesDisplayOptions() {
+        let v = sharedJSON("protocol-v2-vectors.json").first { $0["name"] as? String == "hello_display" }!
+        let payload = hex(v["hex"] as! String).dropFirst(Wire.headerSize)
+        let peer = Wire.parseHello(Data(payload))!
+        XCTAssertEqual(DisplayOptions(hello: peer), DisplayOptions(kind: .metal, queue: 1))
+        XCTAssertEqual(peer["role"] as? String, "control")
+    }
+}
+
+final class VsyncTests: XCTestCase {
+    func testNextRefreshAtOrAfterAMoment() {
+        let p = 1.0 / 60
+        XCTAssertEqual(Vsync.next(after: 9.9, lastTarget: 10, period: p), 10)            // 还没到上次给的目标时刻：就是它
+        XCTAssertEqual(Vsync.next(after: 10, lastTarget: 10, period: p), 10)
+        XCTAssertEqual(Vsync.next(after: 10.001, lastTarget: 10, period: p), 10 + p, accuracy: 1e-9)
+        XCTAssertEqual(Vsync.next(after: 10 + p, lastTarget: 10, period: p), 10 + p, accuracy: 1e-9)
+        XCTAssertEqual(Vsync.next(after: 10 + 2.5 * p, lastTarget: 10, period: p), 10 + 3 * p, accuracy: 1e-9)
+    }
+
+    func testBadInputsReturnTheMomentItself() {
+        XCTAssertEqual(Vsync.next(after: 5, lastTarget: 1, period: 0), 5)
+        XCTAssertEqual(Vsync.next(after: 5, lastTarget: 1, period: -1), 5)
+        XCTAssertEqual(Vsync.next(after: 5, lastTarget: .nan, period: 1), 5)
+        XCTAssertEqual(Vsync.next(after: 5, lastTarget: 1, period: .infinity), 5)
+    }
+}
+
+final class YCbCrTests: XCTestCase {
+    private func check(_ c: (r: Double, g: Double, b: Double), _ r: Double, _ g: Double, _ b: Double,
+                       file: StaticString = #filePath, line: UInt = #line) {
+        // 码值取整带来的误差不到 0.005（半个码值约 0.002，三个分量叠加）
+        XCTAssertEqual(c.r, r, accuracy: 0.006, file: file, line: line)
+        XCTAssertEqual(c.g, g, accuracy: 0.006, file: file, line: line)
+        XCTAssertEqual(c.b, b, accuracy: 0.006, file: file, line: line)
+    }
+
+    func testLimitedRangeBlackWhiteAndGrey() {
+        for bt709 in [true, false] {
+            check(YCbCr.rgb(y: 16, cb: 128, cr: 128, bt709: bt709, fullRange: false), 0, 0, 0)
+            check(YCbCr.rgb(y: 235, cb: 128, cr: 128, bt709: bt709, fullRange: false), 1, 1, 1)
+            check(YCbCr.rgb(y: 126, cb: 128, cr: 128, bt709: bt709, fullRange: false), 0.502, 0.502, 0.502)
+        }
+    }
+
+    func testFullRangeBlackAndWhite() {
+        check(YCbCr.rgb(y: 0, cb: 128, cr: 128, bt709: true, fullRange: true), 0, 0, 0)
+        check(YCbCr.rgb(y: 255, cb: 128, cr: 128, bt709: true, fullRange: true), 1, 1, 1)
+    }
+
+    /// 纯色的码值取自测试图色条的理论值（BT.709 有限范围：红 63/102/240，绿 173/42/26，蓝 32/240/118）。
+    func testBT709LimitedPrimaries() {
+        check(YCbCr.rgb(y: 63, cb: 102, cr: 240, bt709: true, fullRange: false), 1, 0, 0)
+        check(YCbCr.rgb(y: 173, cb: 42, cr: 26, bt709: true, fullRange: false), 0, 1, 0)
+        check(YCbCr.rgb(y: 32, cb: 240, cr: 118, bt709: true, fullRange: false), 0, 0, 1)
+    }
+
+    /// BT.601 有限范围的红是 81/90/240；拿 709 的系数去解就不是纯红——两套系数确实不同。
+    func testBT601DiffersFromBT709() {
+        check(YCbCr.rgb(y: 81, cb: 90, cr: 240, bt709: false, fullRange: false), 1, 0, 0)
+        let wrong = YCbCr.rgb(y: 81, cb: 90, cr: 240, bt709: true, fullRange: false)
+        XCTAssertGreaterThan(abs(wrong.g), 0.03)
+    }
+
+    func testShaderParamsLayout() {
+        let p = YCbCr.shaderParams(bt709: true, fullRange: false, lumaWidth: 2048)
+        XCTAssertEqual(p.count, 8)
+        XCTAssertEqual(p[0], 16.0 / 255.0, accuracy: 1e-6)
+        XCTAssertEqual(p[1], 255.0 / 219.0, accuracy: 1e-6)
+        XCTAssertEqual(p[2], 255.0 / 224.0, accuracy: 1e-6)
+        XCTAssertEqual(p[3], 0.5 / 2048.0, accuracy: 1e-9)       // 色度取样右移半个亮度像素
+        XCTAssertEqual(p[4], 1.5748, accuracy: 1e-4)
+        XCTAssertEqual(p[5], 0.1873, accuracy: 1e-4)
+        XCTAssertEqual(p[6], 0.4681, accuracy: 1e-4)
+        XCTAssertEqual(p[7], 1.8556, accuracy: 1e-4)
+        XCTAssertEqual(YCbCr.shaderParams(bt709: true, fullRange: true, lumaWidth: 0)[0...3], [0, 1, 1, 0])
+    }
+}
+
 final class ReadbackTests: XCTestCase {
     func testClampAlignsToEvenAndStaysInside() {
         XCTAssertEqual(Readback.clamp([10, 20, 300, 400], width: 2048, height: 1536), Readback.Rect(x: 10, y: 20, w: 300, h: 400))
```

- [ ] **Step 2: 实现**

新建 `ios/Core/Sources/USBScreenCore/DisplayOptions.swift`：

```swift
import Foundation

/// 解码出来的帧走哪条路上屏（规格 8.2 的几个候选，做成可切换，上机对比后定）。
enum DisplayKind: String, CaseIterable {
    case immediate   // 解完马上交给系统的视频图层，不按刷新节拍（里程碑 1 的做法）
    case layer       // 按刷新节拍交给系统的视频图层，帧标「立即显示」（里程碑 2 末的做法）
    case timed       // 按刷新节拍交给系统的视频图层，帧带这个周期的目标显示时刻（候选三）
    case contents    // 按刷新节拍把解码结果直接设成普通图层的内容（候选二）
    case metal       // 按刷新节拍自己用 Metal 画（候选一）
}

/// 这次会话怎么显示。电脑在控制连接的握手里用两个可选字段指定（display、queue），对比实验用。
struct DisplayOptions: Equatable {
    /// 握手里不带时的做法。里程碑 3 上机对比后在这里改
    static let standard = DisplayOptions(kind: .layer, queue: 2)

    let kind: DisplayKind
    let queue: Int   // 按节拍显示时等着显示的帧最多排几帧：1 只留最新，2 多垫一帧吸收抖动

    init(kind: DisplayKind, queue: Int) {
        self.kind = kind
        self.queue = min(max(queue, 1), 2)
    }

    /// 从电脑的握手里取。字段缺失、类型不对、取值不认识的，各自退回默认值（旧的电脑端不带这两个字段）。
    init(hello: [String: Any]) {
        let d = DisplayOptions.standard
        let kind = (hello["display"] as? String).flatMap { DisplayKind(rawValue: $0) } ?? d.kind
        var queue = d.queue
        if let n = hello["queue"] as? Int, n == 1 || n == 2 { queue = n }
        self.init(kind: kind, queue: queue)
    }

    /// 解完的帧要不要先排队等刷新节拍
    var paced: Bool { return kind != .immediate }

    /// 每秒统计里报的名字，电脑端按它认这一秒用的是哪种显示方式：如 "layer/2"；不排队的只报 "immediate"
    var label: String { return paced ? "\(kind.rawValue)/\(queue)" : kind.rawValue }
}

/// 刷新时刻的推算。
enum Vsync {
    /// t 之后（含 t）最近的一个刷新时刻。lastTarget 是最近一次刷新回调给的目标显示时刻，period 是刷新周期，单位都是秒。
    /// 不按节拍显示时，用它估「这一帧最早在哪个刷新时刻上屏」，和按节拍显示的目标时刻是同一个口径。
    /// period 不是正数、或任何一项不是有限数时原样返回 t。
    static func next(after t: Double, lastTarget: Double, period: Double) -> Double {
        guard t.isFinite, lastTarget.isFinite, period.isFinite, period > 0 else { return t }
        if t <= lastTarget { return lastTarget }
        // 减去百万分之一个周期：t 正好落在某个刷新时刻上时，浮点误差不该把它推到下一个
        return lastTarget + ((t - lastTarget) / period - 1e-6).rounded(.up) * period
    }
}

/// YCbCr → RGB 的换算系数（自己画的那条显示路径用）。
enum YCbCr {
    /// 交给片元着色器的 8 个数：
    /// [亮度零点, 亮度放大, 色度放大, 色度取样的横向偏移, R 的 Cr 系数, G 的 Cb 系数, G 的 Cr 系数, B 的 Cb 系数]。
    /// 用法：y = (Y − 零点) × 亮度放大；cb、cr = (C − 128/255) × 色度放大；
    /// R = y + a·cr，G = y − b·cb − c·cr，B = y + d·cb。Y、C 是 0～1 的纹理取样值。
    /// 色度取样的横向偏移 = 0.5 ÷ 亮度宽度：H.264 的 4:2:0 色度样本在水平方向与左边那个亮度样本对齐，
    /// 而纹理取样把它当成在两个亮度样本正中间，要右移半个亮度像素取样才对得上。
    static func shaderParams(bt709: Bool, fullRange: Bool, lumaWidth: Int) -> [Float] {
        let kr = bt709 ? 0.2126 : 0.299, kb = bt709 ? 0.0722 : 0.114
        let kg = 1 - kr - kb
        let yZero = fullRange ? 0.0 : 16.0 / 255.0
        let yGain = fullRange ? 1.0 : 255.0 / 219.0
        let cGain = fullRange ? 1.0 : 255.0 / 224.0
        let shift = lumaWidth > 0 ? 0.5 / Double(lumaWidth) : 0
        let rCr = 2 - 2 * kr, bCb = 2 - 2 * kb
        return [yZero, yGain, cGain, shift, rCr, kb * bCb / kg, kr * rCr / kg, bCb].map { Float($0) }
    }

    /// 同一套系数在 CPU 上算一个像素（测试用，也是着色器那几行的说明）。y、cb、cr 是 0～255 的码值，返回 0～1 的 RGB（不裁剪）。
    static func rgb(y: Double, cb: Double, cr: Double, bt709: Bool, fullRange: Bool) -> (r: Double, g: Double, b: Double) {
        let p = shaderParams(bt709: bt709, fullRange: fullRange, lumaWidth: 0).map { Double($0) }
        let yy = (y / 255 - p[0]) * p[1], u = (cb - 128) / 255 * p[2], v = (cr - 128) / 255 * p[2]
        return (yy + p[4] * v, yy - p[5] * u - p[6] * v, yy + p[7] * u)
    }
}
```

```diff
diff --git a/ios/Core/Sources/USBScreenCore/PacingStats.swift b/ios/Core/Sources/USBScreenCore/PacingStats.swift
--- a/ios/Core/Sources/USBScreenCore/PacingStats.swift
+++ b/ios/Core/Sources/USBScreenCore/PacingStats.swift
@@ -11,6 +11,9 @@
     private var lastArrival: Double?    // 上一次解码回调的时刻（秒），跨秒延续
     private var arrivals: [Double] = [] // 解码回调间隔，毫秒
     private var cursor: [Double] = []   // 光标从钩子时刻到下一个刷新时刻，毫秒
+    private var tickMsMax: Double?      // 主线程处理一个刷新周期最长花了多久，毫秒；这一秒没记过为 nil
+    private var leadSum = 0.0           // 各帧「交给图层 → 目标显示时刻」之和，毫秒
+    private var leadCount = 0
 
     /// 每个刷新周期调用一次；newFrames 是上个周期以来新解出的帧数。
     mutating func tick(newFrames: Int) {
@@ -36,6 +39,10 @@
     }
 
     mutating func cursorDelay(ms: Double) { cursor.append(ms) }
+    /// 主线程处理完一个刷新周期（取帧、显示、记统计）用了多久。主线程忙不忙看它。
+    mutating func tickTook(ms: Double) { tickMsMax = max(tickMsMax ?? 0, ms) }
+    /// 显示了一帧：从交给图层到它的目标显示时刻还有多久。帧回报里报的是目标时刻，靠它换算回「交给图层的时刻」。
+    mutating func presented(leadMs: Double) { leadSum += leadMs; leadCount += 1 }
     mutating func inflight(_ n: Int) { inflightMax = max(inflightMax, n) }
 
     /// 最近秩法分位数，p 取 0~100；空数组返回 0。
@@ -49,7 +56,7 @@
     private static func r2(_ v: Double) -> Double { return (v * 100).rounded() / 100 }
 
     /// 取走这一秒的统计（规格 9.6 的字段名）并清零；连续无新帧的计数和上一帧到达时刻不清。
-    /// 这一秒没有样本时不输出 arrive_ms_* / cursor_ms_* 这几个键（写 0 会被当成真实数值）。
+    /// 这一秒没有样本时不输出 arrive_ms_* / cursor_ms_* / tick_ms_max / present_lead_ms 这几个键（写 0 会被当成真实数值）。
     mutating func take() -> [String: Any] {
         var out: [String: Any] = [
             "ticks0": ticks0, "ticks1": ticks1, "ticks2p": ticks2p, "gap_max": gapMax, "ticks_step2": step2,
@@ -65,9 +72,12 @@
             out["cursor_ms_p95"] = PacingStats.r2(PacingStats.percentile(cursor, 95))
             out["cursor_ms_max"] = PacingStats.r2(m)
         }
+        if let m = tickMsMax { out["tick_ms_max"] = PacingStats.r2(m) }
+        if leadCount > 0 { out["present_lead_ms"] = PacingStats.r2(leadSum / Double(leadCount)) }
         // gapMax 清零；跨秒还在继续的空档由下一次 tick 里的 max(gapMax, gap) 带上
         ticks0 = 0; ticks1 = 0; ticks2p = 0; gapMax = 0; inflightMax = 0; step2 = 0
         arrivals.removeAll(); cursor.removeAll()
+        tickMsMax = nil; leadSum = 0; leadCount = 0
         return out
     }
 }
```

- [ ] **Step 3: 提交并推送，等 CI**

Run: `git add ios/Core/Sources/USBScreenCore/DisplayOptions.swift ios/Core/Sources/USBScreenCore/PacingStats.swift ios/Core/Tests/USBScreenCoreTests/CoreTests.swift`
Run: `git commit -m "iPad core: display options from the hello, next-refresh estimate, YCbCr coefficients, tick time and present lead stats" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`
Run: `git push origin m3-latency`（连同任务 2～5 的提交一起上去）
Run: `gh run list --branch m3-latency --limit 3`，再 `gh run watch <id>`
Expected: `core-tests` 通过（原有 39 个加本任务 13 个，共 52 个用例；样例 25 条、非法样例 32 条全部被拒）；`build` 通过（App 还没用到新类型，只是多编一个文件）。编译报错就照报错改，改动的名字或签名写进回报，主控派任务 7 前同步进任务文本。

---

### Task 7: iPad App：显示方式可切（立即 / 按节拍 / 带显示时刻）；回报目标显示时刻；两处耗时打点

**Files:**
- Create: `ios/Sources/Presenters.swift`
- Modify: `ios/Sources/Server.swift`
- Modify: `ios/Sources/App.swift`

**Interfaces:**
- Consumes: 任务 6 的 `DisplayKind`、`DisplayOptions`、`Vsync.next`、`PacingStats.tickTook` / `presented`；现有的 `FramePacer`、`VideoDecoder.Output`。
- Produces:
  - `protocol Presenter`（`layer`、`show(_:target:) -> Bool`、`clear()`、`layout(bounds:videoSize:)`）、`Presenters.make(_ kind:) -> Presenter?`、`SampleLayerPresenter(timed:)`。本任务里 `contents`、`metal` 返回 `nil`（App 退回 `layer`），任务 8 补上。
  - `ServerDelegate.serverControlUp(_ peer: [String: Any])`（签名变了：带上电脑的握手内容）；`Server.takePongUsMax() -> Int`。
  - App：每个控制会话按握手里的 `display` / `queue` 换显示方式（`applyDisplay`）；不带就是 `DisplayOptions.standard`，行为和现在装着的 9278c63 一样。
  - 帧回报和亮度探测结果里的 `t_present` 改报目标显示时刻；每秒统计多出 `display`、`pong_us_max`、`tick_ms_max`、`present_lead_ms`。
- 本任务只动 iPad 端：**实施者不跑电脑端的全量测试**（主控可能正在上机量延迟，Windows 上跑全量会抢 CPU、搅乱数字）。验证靠 CI。
- 行为要点（审查时对着看）：
  - 排队的元素从「包好的样本」换成解码输出本身（`FramePacer<VideoDecoder.Output>`），包样本挪到显示那一刻由 presenter 做。里程碑 2 的规则都保留：超深挤掉的、长期深排被裁掉的、暂停或换世代时清掉的帧照「没显示」回报（`t_present = 0`），被挤掉和裁掉的不参与亮度探测。
  - 换显示方式只发生在新控制会话建立时（`serverControlUp` 排到主线程的那段里），那时排队的帧已清空。
  - 不按节拍（`immediate`）时，目标显示时刻用 `Vsync.next` 从最近一次刷新回调推算。
  - `timed` 用的时间轴接口 `CMTimebaseCreateWithMasterClock` 在新 SDK 里标了弃用（iOS 15 起改名），部署目标 12 只能用它；Swift 侧的参数标签〔未核实〕，CI 报错就照报错改。

- [ ] **Step 1: 新建 `ios/Sources/Presenters.swift`**

```swift
import AVFoundation
import CoreMedia
import QuartzCore

/// 一条上屏的路：拿到解码出来的一帧，让它显示出来。都只在主线程用。
protocol Presenter: AnyObject {
    /// 放进视图里的那个图层
    var layer: CALayer { get }
    /// 显示一帧。target 是这一帧的目标显示时刻（秒，和 CACurrentMediaTime 同一时基）。交不出去返回 false。
    func show(_ image: CVImageBuffer, target: CFTimeInterval) -> Bool
    /// 清掉画面（断开、暂停、新世代）
    func clear()
    /// 视图大小或画面分辨率变了
    func layout(bounds: CGRect, videoSize: CGSize)
}

enum Presenters {
    /// 按显示方式造一条上屏的路；这台设备上造不出来（或这个版本还没有）返回 nil，调用方退回系统视频图层。
    static func make(_ kind: DisplayKind) -> Presenter? {
        switch kind {
        case .immediate, .layer: return SampleLayerPresenter(timed: false)
        case .timed: return SampleLayerPresenter(timed: true)
        case .contents, .metal: return nil
        }
    }
}

/// 系统的视频图层（AVSampleBufferDisplayLayer）。
/// timed 为 false：每帧标「立即显示」，什么时候交就什么时候排上去（里程碑 1、2 的做法）。
/// timed 为 true：帧带目标显示时刻，图层按主机时钟在那个时刻换画面（规格 8.2 候选三）。
final class SampleLayerPresenter: Presenter {
    private let videoLayer = AVSampleBufferDisplayLayer()
    private let timed: Bool
    var layer: CALayer { return videoLayer }

    init(timed: Bool) {
        self.timed = timed
        videoLayer.videoGravity = .resizeAspect
        guard timed else { return }
        // 图层的时间轴接到主机时钟上、从现在起按 1 倍速走：帧的显示时刻就能直接写刷新回调给的目标时刻
        // （主机时钟和 CACurrentMediaTime 是同一个时基〔未核实，上机看 timed 的延迟数字是否合理〕）
        let host = CMClockGetHostTimeClock()
        var tb: CMTimebase?
        CMTimebaseCreateWithMasterClock(allocator: kCFAllocatorDefault, masterClock: host, timebaseOut: &tb)
        if let tb = tb {
            CMTimebaseSetTime(tb, time: CMClockGetTime(host))
            CMTimebaseSetRate(tb, rate: 1)
            videoLayer.controlTimebase = tb
        }
    }

    func show(_ image: CVImageBuffer, target: CFTimeInterval) -> Bool {
        var fmt: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: image, formatDescriptionOut: &fmt)
        guard let f = fmt else { return false }
        let pts = timed ? CMTime(seconds: target, preferredTimescale: 1_000_000) : CMTime.invalid
        var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: pts, decodeTimeStamp: .invalid)
        var sample: CMSampleBuffer?
        CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: image, formatDescription: f,
                                                 sampleTiming: &timing, sampleBufferOut: &sample)
        guard let sb = sample else { return false }
        if !timed, let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: true), CFArrayGetCount(arr) > 0 {
            let dict = unsafeBitCast(CFArrayGetValueAtIndex(arr, 0), to: CFMutableDictionary.self)
            CFDictionarySetValue(dict, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
                                 Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
        }
        if videoLayer.status == .failed { videoLayer.flush() }
        videoLayer.enqueue(sb)
        return true
    }

    func clear() { videoLayer.flushAndRemoveImage() }

    func layout(bounds: CGRect, videoSize: CGSize) { videoLayer.frame = bounds }
}
```

- [ ] **Step 2: `Server.swift`**

```diff
diff --git a/ios/Sources/Server.swift b/ios/Sources/Server.swift
--- a/ios/Sources/Server.swift
+++ b/ios/Sources/Server.swift
@@ -9,8 +9,8 @@
     func serverStateChanged(_ text: String)
     /// 本端握手里除 protocol、role 之外的字段（任意线程）
     func serverHelloFields() -> [String: Any]
-    /// 控制连接握手完成 / 结束（控制读线程）
-    func serverControlUp()
+    /// 控制连接握手完成 / 结束（控制读线程）。peer 是电脑发来的握手内容（里面可能带显示方式的选项）
+    func serverControlUp(_ peer: [String: Any])
     func serverControlDown()
     func serverCursor(_ c: CursorMsg)
     func serverMeasure(_ m: MeasureMsg)
@@ -100,13 +100,14 @@
     static let port: UInt16 = 27100
     weak var delegate: ServerDelegate?
 
-    private let stateLock = NSLock()   // 保护下面六个
+    private let stateLock = NSLock()   // 保护下面七个
     private var session: String?
     private var control: Connection?
     private var video: Connection?
     private var clock = ClockSync()
     private var clockValidFrom: UInt64 = 0  // 发出时刻早于它的心跳，应答回来不计入对时（见 resetClock）
     private var pingSeq: UInt32 = 0
+    private var pongUsMax: UInt64 = 0       // 发一条心跳应答最长花了多久（微秒）；takePongUsMax 取走并清零
     /// 画面消息的交付（serverConfig / serverFrame）和会话切换互斥：
     /// 会话一换，旧画面连接上还在路上的配置和帧就不再交给解码器（否则旧世代号会盖住新会话的世代 1）。
     /// 控制连接的登记 / 注销和随之的 serverControlUp / serverControlDown、状态文字在同一段里做完，
@@ -141,6 +142,15 @@
         return clock.offsetUs
     }
 
+    /// 上次调用以来，发一条心跳应答（从收到请求到发送调用返回）最长花了多少微秒；取走后清零。任意线程。
+    /// 心跳往返变慢时用它分辨：是应答卡在了这条连接的发送上，还是慢在别处。
+    func takePongUsMax() -> Int {
+        stateLock.lock(); defer { stateLock.unlock() }
+        let v = pongUsMax
+        pongUsMax = 0
+        return Int(min(v, UInt64(Int32.max)))
+    }
+
     /// App 回到前台时调用（任意线程）：离开前台期间的对时样本作废，从头对时。
     /// 重置之前发出的心跳，应答这时才回来的也不计入（它的往返时间里含着离开前台的那一段）。
     func resetClock() {
@@ -246,13 +256,13 @@
             return
         }
         switch role {
-        case "control": runControl(conn, sid)
+        case "control": runControl(conn, sid, peer)
         case "video": runVideo(conn, sid)
         default: break  // 不认识的用途（比如以后的 tiles）：关掉
         }
     }
 
-    private func runControl(_ conn: Connection, _ sid: String) {
+    private func runControl(_ conn: Connection, _ sid: String, _ peer: [String: Any]) {
         conn.setReceiveTimeout(seconds: 3)  // 3 秒内控制连接上没收到任何消息就判定断线
         videoGate.lock()  // 等旧画面连接手上那条消息交付完；之后它的消息不再交付
         stateLock.lock()
@@ -260,7 +270,7 @@
         session = sid; control = conn; video = nil
         clock.reset()
         stateLock.unlock()
-        delegate?.serverControlUp()
+        delegate?.serverControlUp(peer)
         delegate?.serverStateChanged("")
         videoGate.unlock()
         // 新的顶掉旧的：旧会话的全部连接关掉
@@ -270,7 +280,12 @@
         loop: while let m = conn.readMessage() {
             switch Msg(rawValue: m.type) {
             case .ping?:
-                if let p = Wire.parsePing(m.payload) { conn.send(Wire.pong(seq: p.seq, t: p.t, tRx: nowUs())) }
+                if let p = Wire.parsePing(m.payload) {
+                    let tRx = nowUs()
+                    conn.send(Wire.pong(seq: p.seq, t: p.t, tRx: tRx))
+                    let took = nowUs() &- tRx
+                    stateLock.lock(); pongUsMax = max(pongUsMax, took); stateLock.unlock()
+                }
             case .pong?:  // 应答不引出任何东西
                 if let p = Wire.parsePong(m.payload) {
                     let now = nowUs()
```

- [ ] **Step 3: `App.swift`**

```diff
diff --git a/ios/Sources/App.swift b/ios/Sources/App.swift
--- a/ios/Sources/App.swift
+++ b/ios/Sources/App.swift
@@ -21,23 +21,17 @@
 final class ViewController: UIViewController, ServerDelegate {
     private let server = Server()
     private let decoder = VideoDecoder()
-    private let videoLayer = AVSampleBufferDisplayLayer()
+    private var presenter: Presenter = SampleLayerPresenter(timed: false)  // 当前这条上屏的路；每个控制会话按握手里的选项换
+    private var display = DisplayOptions.standard                          // 实际生效的显示方式
     private let dot = CALayer()
     private let status = UILabel()      // 屏幕中间的连接状态
     private let recovering = UILabel()  // 角落的小提示：已连上，但这一轮的第一帧还没到
     private let sendQueue = DispatchQueue(label: "control.send")  // 所有发往电脑的消息都从这里发，主线程和解码线程不碰 socket
     private static let invalidSessionCode: Int32 = -12903        // kVTInvalidSessionErr
     private static let invalidSessionGrace = 0.15                // 秒；里程碑 1 实测解码器报错比「暂停」早约 7 ms
-    /// 按刷新节拍显示（规格 8.2）：解完的帧先排队，每个刷新周期显示最旧的一帧。
-    /// 关掉就是原来的「解完马上交给图层」，留着对比用
-    private static let pacedDisplay = true
-    private static let pacerDepth = 2                            // 排队超过这么多帧就丢最旧的：额外延迟约一帧
-
-    /// 解完、包好样本、等着显示的一帧
-    private struct Pending {
-        let out: VideoDecoder.Output
-        let sample: CMSampleBuffer
-    }
+    // 按刷新节拍显示（规格 8.2）：解完的帧先排队，每个刷新周期显示最旧的一帧；不按节拍就是「解完马上交给图层」。
+    // 按不按节拍、最多排几帧（超过就丢最旧的，额外延迟约一帧）、走哪条路上屏，都由 DisplayOptions 定：
+    // 电脑在握手里指定，applyDisplay 生效；presenter 和 display 只在主线程碰
 
     // 以下只在主线程读写
     private var paused = false                // 不在前台（已发过「暂停」）
@@ -47,10 +41,13 @@
     private var lastStats = CACurrentMediaTime()
     private var videoSize = CGSize(width: 1600, height: 1200)
     private var lumaHigh: Bool?               // 亮度探测：上一帧在中点之上还是之下
-    private var pacer = FramePacer<Pending>(capacity: ViewController.pacerDepth)  // 等着显示的帧，每个刷新周期取一帧
+    private var pacer = FramePacer<VideoDecoder.Output>(capacity: DisplayOptions.standard.queue)  // 等着显示的帧，每个刷新周期取一帧
+    private var lastTarget = 0.0              // 最近一次刷新回调给的目标显示时刻（秒）
+    private var framePeriod = 1.0 / 60        // 刷新周期（秒）；和 lastTarget 一起推算不按节拍时一帧最早在哪个刷新时刻上屏
 
-    private let statsLock = NSLock()          // 保护下面三个（解码线程、网络线程和主线程都会碰）
+    private let statsLock = NSLock()          // 保护下面四个（解码线程、网络线程和主线程都会碰）
     private var pacing = PacingStats()
+    private var pacedNow = DisplayOptions.standard.paced  // 现在按不按刷新节拍显示（解码线程记节奏时要知道）
     private var newFrames = 0                 // 只在关掉按节拍显示时用：上个刷新周期以来新解出的帧数
     private var pendingCursor: [UInt64] = []  // 上个刷新周期以来画过的光标消息的钩子时刻
 
@@ -66,8 +63,7 @@
     override func viewDidLoad() {
         super.viewDidLoad()
         view.backgroundColor = .black
-        videoLayer.videoGravity = .resizeAspect
-        view.layer.addSublayer(videoLayer)
+        view.layer.addSublayer(presenter.layer)
         dot.bounds = CGRect(x: 0, y: 0, width: 14, height: 14)
         dot.cornerRadius = 7
         dot.backgroundColor = UIColor.white.cgColor
@@ -112,7 +108,7 @@
 
     override func viewDidLayoutSubviews() {
         super.viewDidLayoutSubviews()
-        videoLayer.frame = view.bounds
+        presenter.layout(bounds: view.bounds, videoSize: videoSize)
         status.frame = CGRect(x: 0, y: view.bounds.midY - 20, width: view.bounds.width, height: 40)
         recovering.frame = CGRect(x: 12, y: view.bounds.maxY - 28, width: 120, height: 20)
     }
@@ -123,6 +119,27 @@
         recovering.isHidden = !on
     }
 
+    /// 换显示方式（新的控制会话按握手里的选项来）。这台设备上造不出来的方式退回系统视频图层。
+    /// 只在主线程调用；调用前排队的帧已经清空。
+    private func applyDisplay(_ wanted: DisplayOptions) {
+        if wanted == display { return }
+        var effective = wanted
+        var made = Presenters.make(wanted.kind)
+        if made == nil {
+            effective = DisplayOptions(kind: .layer, queue: wanted.queue)
+            made = Presenters.make(.layer)
+        }
+        guard let next = made else { return }
+        presenter.clear()
+        presenter.layer.removeFromSuperlayer()
+        presenter = next
+        view.layer.insertSublayer(next.layer, at: 0)   // 垫在最底下：光标点和状态文字都在它上面
+        next.layout(bounds: view.bounds, videoSize: videoSize)
+        display = effective
+        pacer = FramePacer<VideoDecoder.Output>(capacity: effective.queue)
+        statsLock.lock(); pacedNow = effective.paced; statsLock.unlock()
+    }
+
     /// 节奏统计从头记（新会话、回到前台）：否则第一条「帧间隔」会是断开或暂停的时长。任意线程。
     private func resetPacing() {
         statsLock.lock()
@@ -150,7 +167,7 @@
         }
         decoder.invalidate()
         dropPending(ack: true)                 // 排着没显示的帧不显示了，照「没显示」回报
-        videoLayer.flushAndRemoveImage()
+        presenter.clear()
         setAwaitingFrame(server.hasControl)
         resumeWaitSince = nil
     }
@@ -177,6 +194,13 @@
     // MARK: 每个刷新周期
 
     @objc private func tick(_ link: CADisplayLink) {
+        let began = CACurrentMediaTime()
+        defer {  // 主线程处理这个刷新周期花了多久（含显示一帧）
+            let ms = (CACurrentMediaTime() - began) * 1000
+            statsLock.lock(); pacing.tickTook(ms: ms); statsLock.unlock()
+        }
+        lastTarget = link.targetTimestamp
+        if link.duration > 0 { framePeriod = link.duration }
         let now = link.timestamp
         if paused {
             // 不在前台：不记节奏、不发统计（这段时间没有画面，记下来只会被当成卡顿）
@@ -188,8 +212,8 @@
         var shown = 0
         let next = pacer.pop()
         // 队列长期多垫着一帧时裁掉的最旧那帧：没显示，回报 0，不参与亮度探测
-        if let old = next.trimmed { report(old.out, tPresent: 0, probe: false) }
-        if let p = next.frame { present(p); shown = 1 }
+        if let old = next.trimmed { report(old, tPresent: 0, probe: false) }
+        if let out = next.frame { present(out, target: link.targetTimestamp); shown = 1 }
         if roundStarting {
             // 新会话或刚回到前台，首帧还没显示：等画面的这一段不是卡顿，不记节奏、不发统计；该要完整帧照要
             statsLock.lock(); pendingCursor.removeAll(); statsLock.unlock()
@@ -251,6 +275,8 @@
         fields["queue_max"] = q.queueMax                                 // 这一秒等着显示的帧最多排了几帧
         fields["late_drop"] = q.lateDrop                                 // 这一秒因排队超深丢掉的帧数
         fields["queue_avg"] = (q.queueAvg * 100).rounded() / 100         // 这一秒各周期取帧前排着几帧，平均
+        fields["display"] = display.label                                // 实际生效的显示方式和排队深度，如 "layer/2"
+        fields["pong_us_max"] = server.takePongUsMax()                   // 这一秒发一条心跳应答最长花了多久（微秒）
         fields["last_error"] = s.lastError
         fields["thermal"] = ProcessInfo.processInfo.thermalState.rawValue  // 0 正常、1 偏热、2 严重、3 危急
         if !s.vtMatrix.isEmpty { fields["vt_matrix"] = s.vtMatrix }      // 解码器自己标的色彩矩阵，核对颜色用
@@ -261,49 +287,41 @@
 
     private func decoded(_ out: VideoDecoder.Output) {
         statsLock.lock()
-        if !ViewController.pacedDisplay { newFrames += 1 }
+        if !pacedNow { newFrames += 1 }
         pacing.frameArrived(at: CACurrentMediaTime())
         statsLock.unlock()
-        var fmt: CMVideoFormatDescription?
-        CMVideoFormatDescriptionCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: out.image, formatDescriptionOut: &fmt)
-        var sample: CMSampleBuffer?
-        if let f = fmt {
-            var timing = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: .invalid, decodeTimeStamp: .invalid)
-            CMSampleBufferCreateReadyWithImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: out.image, formatDescription: f,
-                                                     sampleTiming: &timing, sampleBufferOut: &sample)
-        }
-        if let sb = sample, let arr = CMSampleBufferGetSampleAttachmentsArray(sb, createIfNecessary: true), CFArrayGetCount(arr) > 0 {
-            let dict = unsafeBitCast(CFArrayGetValueAtIndex(arr, 0), to: CFMutableDictionary.self)
-            CFDictionarySetValue(dict, Unmanaged.passUnretained(kCMSampleAttachmentKey_DisplayImmediately).toOpaque(),
-                                 Unmanaged.passUnretained(kCFBooleanTrue).toOpaque())
-        }
-        let ready = sample
+        // 包成样本、交给图层都在显示那一刻由 presenter 做（各条上屏的路要的东西不一样）
         DispatchQueue.main.async {
-            // 没显示的帧（暂停期间到的、包不成样本的）回报 0
-            guard let sb = ready, !self.paused else { self.report(out, tPresent: 0, probe: true); return }
-            let p = Pending(out: out, sample: sb)
-            if ViewController.pacedDisplay {
+            // 没显示的帧（暂停期间到的、交不出去的）回报 0
+            guard !self.paused else { self.report(out, tPresent: 0, probe: true); return }
+            if self.display.paced {
                 // 排队等下一个刷新周期；超深被挤掉的那帧没显示过，回报 0，也不参与亮度探测
-                if let old = self.pacer.push(p) { self.report(old.out, tPresent: 0, probe: false) }
+                if let old = self.pacer.push(out) { self.report(old, tPresent: 0, probe: false) }
             } else {
-                self.present(p)
+                // 不按节拍：现在就交，它最早在此刻之后最近的那个刷新时刻上屏
+                self.present(out, target: Vsync.next(after: CACurrentMediaTime(), lastTarget: self.lastTarget,
+                                                     period: self.framePeriod))
             }
         }
     }
 
     // MARK: 显示与回报（主线程）
 
-    /// 把一帧交给图层（立即显示），并回报；提交显示的时刻取交给图层之后的现在。只在前台调用。
-    private func present(_ p: Pending) {
-        if videoLayer.status == .failed { videoLayer.flush() }
-        videoLayer.enqueue(p.sample)
-        let tPresent = nowUs()
+    /// 把一帧显示出来并回报。target 是它的目标显示时刻（秒）：按节拍显示时是这个刷新周期的目标时刻，
+    /// 不按节拍时是交出去之后最近的那个刷新时刻。回报里的「提交显示」填的就是它（规格 4.1 甲），
+    /// 不再是交给图层的那一刻；两者之差记进统计（present_lead_ms），旧数字靠它换算。只在前台调用。
+    private func present(_ out: VideoDecoder.Output, target: CFTimeInterval) {
+        guard presenter.show(out.image, target: target) else { report(out, tPresent: 0, probe: true); return }
+        let handed = CACurrentMediaTime()
+        let shownAt = max(target, handed)      // 交出去的时刻已经过了目标时刻（主线程晚了）：不能早于交出去
+        statsLock.lock(); pacing.presented(leadMs: (shownAt - handed) * 1000); statsLock.unlock()
+        let tPresent = shownAt.isFinite && shownAt > 0 ? UInt64(shownAt * 1_000_000) : nowUs()
         if awaitingFrame { setAwaitingFrame(false) }
         if roundStarting {  // 这一轮的首帧：从现在起照常记节奏、发统计
             roundStarting = false
             lastStats = CACurrentMediaTime()
         }
-        report(p.out, tPresent: tPresent, probe: true)
+        report(out, tPresent: tPresent, probe: true)
     }
 
     /// 帧回报；tPresent 为 0 表示这帧没显示。probe 为 false 时不参与亮度探测（排队时被丢掉的帧）。
@@ -324,7 +342,7 @@
     /// 丢掉排着还没显示的帧。ack 为 true 时照「没显示」回报（电脑端按回报数未确认的帧）；
     /// 控制会话换了或断了时不回报：旧会话的回报不能发到新会话上。
     private func dropPending(ack: Bool) {
-        for p in pacer.clear() where ack { report(p.out, tPresent: 0, probe: false) }
+        for out in pacer.clear() where ack { report(out, tPresent: 0, probe: false) }
     }
 
     // MARK: ServerDelegate（网络线程）
@@ -360,7 +378,8 @@
     }
 
     /// 新的控制会话。可能是顶掉旧会话来的（那时旧会话不会再报 serverControlDown），所以这里把每样状态都重置一遍。
-    func serverControlUp() {
+    func serverControlUp(_ peer: [String: Any]) {
+        let wanted = DisplayOptions(hello: peer)   // 这次会话怎么显示；电脑没指定就是默认
         decoder.reset()
         decoder.probeLuma = false
         resetPacing()
@@ -368,7 +387,8 @@
             self.lumaHigh = nil
             self.dropPending(ack: false)           // 旧会话排着没显示的帧不要
             _ = self.pacer.takeStats()
-            self.videoLayer.flushAndRemoveImage()  // 被顶掉的旧会话留下的画面不留
+            self.presenter.clear()                 // 被顶掉的旧会话留下的画面不留
+            self.applyDisplay(wanted)              // 排队的帧已清空，这时换显示方式
             self.setAwaitingFrame(true)
             self.roundStarting = true              // 首帧显示前不记节奏、不发统计
             self.resumeWaitSince = nil
@@ -384,7 +404,7 @@
         decoder.probeLuma = false
         DispatchQueue.main.async {
             self.dropPending(ack: false)           // 排着没显示的帧不要，否则下个刷新周期又把旧画面补回来
-            self.videoLayer.flushAndRemoveImage()  // 断开时清掉旧画面
+            self.presenter.clear()                 // 断开时清掉旧画面
             self.dot.isHidden = true
             self.lumaHigh = nil
             self.setAwaitingFrame(false)
@@ -421,8 +441,9 @@
         decoder.configure(c)
         DispatchQueue.main.async {
             if c.width > 0, c.height > 0 { self.videoSize = CGSize(width: Int(c.width), height: Int(c.height)) }
+            self.presenter.layout(bounds: self.view.bounds, videoSize: self.videoSize)
             self.dropPending(ack: true)            // 旧世代排着没显示的帧不显示了
-            self.videoLayer.flushAndRemoveImage()  // 新世代：旧画面不可靠，等这一世代的完整帧
+            self.presenter.clear()                 // 新世代：旧画面不可靠，等这一世代的完整帧
             self.setAwaitingFrame(true)
         }
     }
```

改完自查：`grep -n "videoLayer\|Pending(\|pacedDisplay\|pacerDepth" ios/Sources/App.swift` 应当没有输出（`dropPending` 这个函数名还在，不算）。

- [ ] **Step 4: 提交并推送，等 CI**

Run: `git add ios/Sources/Presenters.swift ios/Sources/Server.swift ios/Sources/App.swift`
Run: `git commit -m "iPad: display path chosen per session from the hello (immediate, paced, timed); acks carry the target display time; pong and tick timing stats" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`
Run: `git push origin m3-latency`
Run: `gh run list --branch m3-latency --limit 3`，再 `gh run watch <id>`
Expected: `core-tests`、`build` 都通过，产物 `USBSecondScreen-ipa` 的 `USBBuild` 是这次的提交号。不装包（任务 8 之后一起装）。

---

### Task 8: iPad App：另两条显示路径（Metal 自己画；直接设图层内容为可选项）；失败原因让电脑端看得到

**Files:**
- Modify: `ios/Sources/Presenters.swift`
- Modify: `ios/Sources/VideoDecoder.swift`
- Modify: `ios/Sources/App.swift`

**Interfaces:**
- Consumes: 任务 7 的 `Presenter`、`Presenters.make`；任务 6 的 `YCbCr.shaderParams`。
- Produces: `MetalPresenter`（`init?()`，这台设备造不出来时返回 `nil`，App 退回 `layer`，统计里的 `display` 会如实报 `layer/…`）、`ContentsPresenter`。握手里的 `metal`、`contents` 从此生效。
- **优先级：Metal 在前。** 里程碑 7 必须用它；`contents` 是可选项，CI 上它单独出问题而一时修不好时，可以让 `Presenters.make(.contents)` 先返回 `nil` 并在回报里写明，不要卡住 Metal。
- **失败要远程看得到**（iPad 上没有日志可翻）：`Presenters.fail(文字)` / `Presenters.takeError()`。着色器编不过、渲染管线或纹理缓存建不起来、某一帧转不成纹理、拿不到可绘制对象，都把原因（含系统给的错误文字或返回码）记下；App 每秒取走放进统计的 `display_error`，电脑端日志的 `iPad {…}` 行里就有。没有失败时不带这个键。
- 解码输出的画面属性加 `kCVPixelBufferMetalCompatibilityKey: true`（`VideoDecoder.configure` 建会话的那张表）：不声明的话零拷贝成纹理可能失败。对别的显示路径没有影响〔未核实：解码耗时是否不变，任务 13 第 2 步和旧包对比时顺带看 `decode_ms_avg`〕。
- 本任务只动 iPad 端：**实施者不跑电脑端的全量测试**（主控可能正在上机量延迟，Windows 上跑全量会抢 CPU、搅乱数字）。验证靠 CI。
- 都是〔未核实〕、要上机才知道的：4:2:0 双平面的 IOSurface 能不能直接当图层内容、颜色对不对（设计第 14 节第 13 项）；运行时编译着色器在 iOS 12 的 A7 上是否通过；全屏不透明的 Metal 图层会不会少一帧（第 14 项）。任务 13 第 3 步逐条看。
- 着色器里色度取样右移半个亮度像素（`YCbCr.shaderParams` 的第 4 个数）：H.264 的 4:2:0 色度在水平方向和左边的亮度样本对齐，不移的话彩色文字边缘会偏四分之一个色度像素。

- [ ] **Step 1: 实现**

```diff
diff --git a/ios/Sources/Presenters.swift b/ios/Sources/Presenters.swift
--- a/ios/Sources/Presenters.swift
+++ b/ios/Sources/Presenters.swift
@@ -1,5 +1,7 @@
 import AVFoundation
 import CoreMedia
+import CoreVideo
+import Metal
 import QuartzCore
 
 /// 一条上屏的路：拿到解码出来的一帧，让它显示出来。都只在主线程用。
@@ -15,12 +17,22 @@
 }
 
 enum Presenters {
+    /// 最近一次失败的原因（某条路造不出来、某一帧画不出来）。App 每秒取走，放进统计的 display_error，
+    /// 电脑端日志里就看得到 iPad 上为什么没按请求的方式显示。只在主线程碰。
+    private static var lastError: String?
+    static func fail(_ text: String) { lastError = text }
+    static func takeError() -> String? {
+        defer { lastError = nil }
+        return lastError
+    }
+
     /// 按显示方式造一条上屏的路；这台设备上造不出来（或这个版本还没有）返回 nil，调用方退回系统视频图层。
     static func make(_ kind: DisplayKind) -> Presenter? {
         switch kind {
         case .immediate, .layer: return SampleLayerPresenter(timed: false)
         case .timed: return SampleLayerPresenter(timed: true)
-        case .contents, .metal: return nil
+        case .contents: return ContentsPresenter()
+        case .metal: return MetalPresenter()
         }
     }
 }
@@ -73,3 +85,180 @@
 
     func layout(bounds: CGRect, videoSize: CGSize) { videoLayer.frame = bounds }
 }
+
+/// 画面按原比例放进视图后占的矩形（4:3 的画面在这台 iPad 上就是整个屏幕）。
+private func fitted(_ videoSize: CGSize, in bounds: CGRect) -> CGRect {
+    guard videoSize.width > 0, videoSize.height > 0 else { return bounds }
+    return AVMakeRect(aspectRatio: videoSize, insideRect: bounds)
+}
+
+/// （可选项：上机时排在 Metal 之后，时间不够可以不测。）
+/// 规格 8.2 候选二：把解码结果背后的那块显存（IOSurface）直接设成普通图层的内容，不经系统的视频图层，也不自己画。
+/// 转色由系统合成器做，按画面上带的色彩标记来（解码器那边已经按画面配置标好）。
+/// 〔未核实〕这台设备上 4:2:0 双平面的 IOSurface 能不能直接当图层内容、颜色对不对：上机看截图和回传。
+final class ContentsPresenter: Presenter {
+    private let imageLayer = CALayer()
+    var layer: CALayer { return imageLayer }
+
+    init() {
+        imageLayer.isOpaque = true
+        imageLayer.contentsGravity = .resize
+        imageLayer.magnificationFilter = .linear
+        imageLayer.minificationFilter = .linear
+    }
+
+    func show(_ image: CVImageBuffer, target: CFTimeInterval) -> Bool {
+        guard let surface = CVPixelBufferGetIOSurface(image)?.takeUnretainedValue() else {
+            Presenters.fail("contents: 画面背后没有 IOSurface")
+            return false
+        }
+        CATransaction.begin()
+        CATransaction.setDisableActions(true)   // 换内容不要系统自带的渐变动画
+        imageLayer.contents = surface
+        CATransaction.commit()
+        return true
+    }
+
+    func clear() {
+        CATransaction.begin()
+        CATransaction.setDisableActions(true)
+        imageLayer.contents = nil
+        CATransaction.commit()
+    }
+
+    func layout(bounds: CGRect, videoSize: CGSize) {
+        CATransaction.begin()
+        CATransaction.setDisableActions(true)
+        imageLayer.frame = fitted(videoSize, in: bounds)
+        CATransaction.commit()
+    }
+}
+
+/// 规格 8.2 候选一：自己用 Metal 画。解码结果的两个平面（亮度、色度）零拷贝成两张纹理，
+/// 片元着色器按 YCbCr 的系数转成 RGB，画满一个可绘制对象后提交。里程碑 7 的图块合成要落在这条路上。
+/// 这台设备不支持 Metal、或着色器编不过时 init 返回 nil，原因记进 Presenters.fail（电脑端日志里的 display_error）。
+final class MetalPresenter: Presenter {
+    private let metalLayer = CAMetalLayer()
+    private let queue: MTLCommandQueue
+    private let pipeline: MTLRenderPipelineState
+    private var cache: CVMetalTextureCache?
+    var layer: CALayer { return metalLayer }
+
+    /// 一个盖满屏幕的三角形（不用顶点缓冲）；片元里按 YCbCr.shaderParams 的 8 个数转色。
+    private static let shader = """
+    #include <metal_stdlib>
+    using namespace metal;
+    struct VOut { float4 pos [[position]]; float2 uv; };
+    vertex VOut vtx(uint vid [[vertex_id]]) {
+        float2 p = float2((vid << 1) & 2, vid & 2);
+        VOut o;
+        o.pos = float4(p * 2.0 - 1.0, 0.0, 1.0);
+        o.uv = float2(p.x, 1.0 - p.y);
+        return o;
+    }
+    struct Params { float4 scale; float4 coef; };
+    fragment float4 frag(VOut in [[stage_in]], texture2d<float> ytex [[texture(0)]], texture2d<float> ctex [[texture(1)]],
+                         constant Params &p [[buffer(0)]]) {
+        constexpr sampler s(filter::linear, address::clamp_to_edge);
+        float y = (ytex.sample(s, in.uv).r - p.scale.x) * p.scale.y;
+        float2 c = (ctex.sample(s, in.uv + float2(p.scale.w, 0.0)).rg - 128.0 / 255.0) * p.scale.z;
+        return float4(y + p.coef.x * c.y, y - p.coef.y * c.x - p.coef.z * c.y, y + p.coef.w * c.x, 1.0);
+    }
+    """
+
+    init?() {
+        guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue() else {
+            Presenters.fail("metal: 没有可用的 Metal 设备")
+            return nil
+        }
+        let pipeline: MTLRenderPipelineState
+        do {
+            let library = try device.makeLibrary(source: MetalPresenter.shader, options: nil)
+            let desc = MTLRenderPipelineDescriptor()
+            desc.vertexFunction = library.makeFunction(name: "vtx")
+            desc.fragmentFunction = library.makeFunction(name: "frag")
+            desc.colorAttachments[0].pixelFormat = .bgra8Unorm
+            pipeline = try device.makeRenderPipelineState(descriptor: desc)
+        } catch {
+            Presenters.fail("metal: 着色器或渲染管线建不起来：\(error)")
+            return nil
+        }
+        var cache: CVMetalTextureCache?
+        let made = CVMetalTextureCacheCreate(kCFAllocatorDefault, nil, device, nil, &cache)
+        guard made == kCVReturnSuccess, cache != nil else {
+            Presenters.fail("metal: 纹理缓存建不起来（\(made)）")
+            return nil
+        }
+        self.queue = queue
+        self.pipeline = pipeline
+        self.cache = cache
+        metalLayer.device = device
+        metalLayer.pixelFormat = .bgra8Unorm
+        metalLayer.framebufferOnly = true
+        metalLayer.isOpaque = true
+        metalLayer.magnificationFilter = .linear
+        metalLayer.isHidden = true   // 画出第一帧之前不露出没初始化的内容
+    }
+
+    func show(_ image: CVImageBuffer, target: CFTimeInterval) -> Bool {
+        guard let cache = cache, CVPixelBufferGetPlaneCount(image) == 2 else { return false }
+        let w = CVPixelBufferGetWidthOfPlane(image, 0), h = CVPixelBufferGetHeightOfPlane(image, 0)
+        let size = CGSize(width: w, height: h)
+        if metalLayer.drawableSize != size { metalLayer.drawableSize = size }   // 可绘制对象和画面一样大：原生分辨率时一比一
+        var yRef: CVMetalTexture?, cRef: CVMetalTexture?
+        let sy = CVMetalTextureCacheCreateTextureFromImage(kCFAllocatorDefault, cache, image, nil, .r8Unorm, w, h, 0, &yRef)
+        let sc = CVMetalTextureCacheCreateTextureFromImage(kCFAllocatorDefault, cache, image, nil, .rg8Unorm,
+                                                           CVPixelBufferGetWidthOfPlane(image, 1), CVPixelBufferGetHeightOfPlane(image, 1), 1, &cRef)
+        guard let yr = yRef, let cr = cRef, let yTex = CVMetalTextureGetTexture(yr), let cTex = CVMetalTextureGetTexture(cr) else {
+            Presenters.fail("metal: 画面转不成纹理（亮度 \(sy)，色度 \(sc)）")
+            return false
+        }
+        guard let drawable = metalLayer.nextDrawable(), let cmd = queue.makeCommandBuffer() else {
+            Presenters.fail("metal: 拿不到可绘制对象或命令缓冲")
+            return false
+        }
+        let pass = MTLRenderPassDescriptor()
+        pass.colorAttachments[0].texture = drawable.texture
+        pass.colorAttachments[0].loadAction = .dontCare
+        pass.colorAttachments[0].storeAction = .store
+        guard let enc = cmd.makeRenderCommandEncoder(descriptor: pass) else {
+            Presenters.fail("metal: 建不了渲染编码器")
+            return false
+        }
+        // 范围看解码输出的像素格式，矩阵看画面上的标记（画面配置说 BT.709 时解码器那边已经标上；没标按 BT.601）
+        let full = CVPixelBufferGetPixelFormatType(image) == kCVPixelFormatType_420YpCbCr8BiPlanarFullRange
+        let matrix = CVBufferGetAttachment(image, kCVImageBufferYCbCrMatrixKey, nil)?.takeUnretainedValue()
+        let bt709 = matrix.map { CFEqual($0, kCVImageBufferYCbCrMatrix_ITU_R_709_2) } ?? false
+        let params = YCbCr.shaderParams(bt709: bt709, fullRange: full, lumaWidth: w)
+        enc.setRenderPipelineState(pipeline)
+        enc.setFragmentTexture(yTex, index: 0)
+        enc.setFragmentTexture(cTex, index: 1)
+        params.withUnsafeBytes { enc.setFragmentBytes($0.baseAddress!, length: $0.count, index: 0) }
+        enc.drawPrimitives(type: .triangle, vertexStart: 0, vertexCount: 3)
+        enc.endEncoding()
+        cmd.addCompletedHandler { _ in _ = (yr, cr, image) }   // 显卡画完之前，纹理和它背后的画面不能放
+        cmd.present(drawable)
+        cmd.commit()
+        if metalLayer.isHidden {
+            CATransaction.begin()
+            CATransaction.setDisableActions(true)
+            metalLayer.isHidden = false
+            CATransaction.commit()
+        }
+        return true
+    }
+
+    func clear() {
+        CATransaction.begin()
+        CATransaction.setDisableActions(true)
+        metalLayer.isHidden = true
+        CATransaction.commit()
+    }
+
+    func layout(bounds: CGRect, videoSize: CGSize) {
+        CATransaction.begin()
+        CATransaction.setDisableActions(true)
+        metalLayer.frame = fitted(videoSize, in: bounds)
+        CATransaction.commit()
+    }
+}
```

```diff
diff --git a/ios/Sources/VideoDecoder.swift b/ios/Sources/VideoDecoder.swift
--- a/ios/Sources/VideoDecoder.swift
+++ b/ios/Sources/VideoDecoder.swift
@@ -110,8 +110,10 @@
         }
         if st == noErr, let f = fmt {
             let pixelFormat = full ? kCVPixelFormatType_420YpCbCr8BiPlanarFullRange : kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange
+            // Metal 兼容：自己画的那条显示路径要把这块画面零拷贝成纹理，不声明的话建纹理可能失败
             let attrs: [CFString: Any] = [kCVPixelBufferPixelFormatTypeKey: pixelFormat,
-                                          kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any]]
+                                          kCVPixelBufferIOSurfacePropertiesKey: [:] as [String: Any],
+                                          kCVPixelBufferMetalCompatibilityKey: true]
             var s: VTDecompressionSession?
             st = VTDecompressionSessionCreate(allocator: kCFAllocatorDefault, formatDescription: f, decoderSpecification: nil,
                                               imageBufferAttributes: attrs as CFDictionary, outputCallback: nil, decompressionSessionOut: &s)
```

```diff
diff --git a/ios/Sources/App.swift b/ios/Sources/App.swift
--- a/ios/Sources/App.swift
+++ b/ios/Sources/App.swift
@@ -277,6 +277,7 @@
         fields["queue_avg"] = (q.queueAvg * 100).rounded() / 100         // 这一秒各周期取帧前排着几帧，平均
         fields["display"] = display.label                                // 实际生效的显示方式和排队深度，如 "layer/2"
         fields["pong_us_max"] = server.takePongUsMax()                   // 这一秒发一条心跳应答最长花了多久（微秒）
+        if let e = Presenters.takeError() { fields["display_error"] = e } // 请求的显示方式造不出来或画不出来：原因让电脑端看到
         fields["last_error"] = s.lastError
         fields["thermal"] = ProcessInfo.processInfo.thermalState.rawValue  // 0 正常、1 偏热、2 严重、3 危急
         if !s.vtMatrix.isEmpty { fields["vt_matrix"] = s.vtMatrix }      // 解码器自己标的色彩矩阵，核对颜色用
```

- [ ] **Step 2: 提交并推送，等 CI**

Run: `git add ios/Sources/Presenters.swift ios/Sources/VideoDecoder.swift ios/Sources/App.swift`
Run: `git commit -m "iPad: Metal NV12 renderer and IOSurface-as-contents display paths; display failures reported in stats" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`
Run: `git push origin m3-latency`
Run: `gh run list --branch m3-latency --limit 3`，再 `gh run watch <id>`
Expected: 两个 job 通过。记下这次的提交号：任务 13 装的就是这个包。

---

### Task 9: 【主控】dts 警告查清；FLV 上机：每帧真的不再等下一帧

不派给实施者。依赖任务 2、3 和任务 2.1 的颜色结论；截屏路径用 `vpp`（任务 2.0 或 2.1 判它不能用时换成 `cpu709`，下面写作 `<路径>`）。可以在实施者做任务 6～8（iPad 端）时并行做，iPad 上还是 9278c63，够用。要停日常副屏。结果写进实验记录第 3 节。

**Files:**
- Modify: `docs/notes/step2-m3-experiments.md`（第 3 节）
- Create（不进仓库）: `.superpowers/m3/flvcheck.py`

**Interfaces:**
- Produces: `dts 警告的原因和处理 = …`；`FLV 逐帧即到 = 是 / 否`；`留存码流和回放不受影响 = 是 / 否`。封装做不做默认在任务 10 和延迟数字一起判。

- [ ] **Step 1: dts 警告是什么、要不要管（两种封装都录）**

已知（主控 12-04 晚实测）：`vpp` 路径输出到 null 时警告是 warning 级，原文形如 `205 >= 205`，偶发——是相邻两帧时间戳相等，不是倒退。这一步补上真正要用的两种封装。

虚拟屏先全屏开着测试图（另开一个窗口跑 `python -m usbscreen measure chart --mode native`），截屏序号现查，不写死：

Run: `python -c "from usbscreen import video; print(video.find_output(r'..\bin\ffmpeg.exe', 2048, 1536))"`（下面写作 `<序号>`）
Run: `..\bin\ffmpeg.exe -hide_banner -loglevel warning -fflags nobuffer -init_hw_device d3d11va=dx -filter_hw_device dx -f lavfi -i "ddagrab=output_idx=<序号>:framerate=60:draw_mouse=0,vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio" -fps_mode passthrough -c:v h264_amf -usage ultralowlatency -rc cbr -b:v 25M -bf 0 -g 1000000 -t 10 -flvflags no_duration_filesize -f flv ..\.superpowers\m3\dts.flv 2> ..\.superpowers\m3\dts-flv.log`
Run: 同一条命令，把 `-flvflags no_duration_filesize -f flv ..\.superpowers\m3\dts.flv` 换成 `-bsf:v dump_extra -f h264 ..\.superpowers\m3\dts.h264`，日志存 `dts-h264.log`
Run: `..\bin\ffprobe.exe -v error -select_streams v:0 -show_entries packet=dts_time -of csv=p=0 ..\.superpowers\m3\dts.flv > ..\.superpowers\m3\dts.txt`

看四样，都记下：两份日志里警告的原文和条数；两个文件的帧数（`ffprobe -count_packets`，应当都约 600）；`dts.txt` 里相邻两个时间戳相等的有几对、倒退的有几对、间隔的中位；两条命令把 `-loglevel` 换成 `error` 各再跑 5 秒，看警告还出不出（`VideoSource` 只留 `error` 级的末 50 行，出的话会把真正的报错挤掉）。看完删掉 `dts.flv`、`dts.h264`。

| 看到的 | 处理 |
|---|---|
| 两种封装都只在 warning 级出现，帧数对 | 本程序不用时间戳，不处理；把原因（相等 / 倒退各多少对）写进记录 |
| error 级也刷屏，或 FLV 输出因此中断、丢帧 | 依次试两个办法，每个都重做本步：① 输出选项里加 `-enc_time_base 1:1000000`（让编码器用微秒时间基，两帧不再挤进同一格〔未核实〕）；② 滤镜尾部后面加 `,settb=1/1000000,setpts=RTCTIME-RTCSTART`（时间戳按墙上时钟严格递增〔未核实〕）。哪个管用记下来，任务 16 落进 `vpp` 条目；都不管用就**停下汇报** |
| 时间戳成片相等（比如每两帧一样） | 有重复帧混在里面：回任务 2.0 核对「每秒真实新画面」是不是被它虚增了，结论写进记录 |

- [ ] **Step 2: 直接量到达时刻**

把下面的脚本存成 `.superpowers/m3/flvcheck.py`，停掉日常副屏后跑 `python ..\.superpowers\m3\flvcheck.py <路径>`（它自己用 `find_output` 找截屏序号）。

```python
"""两种封装下每帧到达本程序的时刻（主控工具，不进仓库）。Windows，pc 目录运行，先停日常副屏：

    python ..\\.superpowers\\m3\\flvcheck.py [截屏路径名，默认 video.CAPTURE]

用 5 帧/秒实截虚拟屏（帧间隔 200 ms，差一帧一眼看得出），同一条路径各跑一遍裸码流和 FLV，
打印前 8 帧的到达时刻（从起进程算）。不存码流、不显示画面。
"""
import statistics
import sys
import time

sys.path.insert(0, ".")
from usbscreen import video  # noqa: E402

FF = r"..\bin\ffmpeg.exe"
name = sys.argv[1] if len(sys.argv) > 1 else video.CAPTURE
mode = video.MODES["native"]
out = video.find_output(FF, mode.width, mode.height)
first = {}
for container in video.CONTAINERS:
    t0 = time.perf_counter()
    src = video.VideoSource(video.ffmpeg_cmd(FF, out, fps=5, capture=name, container=container))
    times = []
    try:
        for au in src.frames():
            times.append(time.perf_counter() - t0)
            if len(times) >= 20:
                break
    finally:
        src.close()
    gaps = [b - a for a, b in zip(times[2:], times[3:])]
    first[container] = times[0] if times else None
    print(f"{container}: {len(times)} 帧，前 8 帧到达 {[round(t, 2) for t in times[:8]]}，"
          f"间隔中位 {statistics.median(gaps) * 1000:.0f} ms" if gaps else f"{container}: 只有 {len(times)} 帧\n{src.stderr_tail()}")
if all(first.values()):
    print(f"首帧到达：FLV 比裸码流早 {(first['h264'] - first['flv']) * 1000:.0f} ms（一个帧间隔是 200 ms）")
```

Expected: 两种封装都是 20 帧、间隔中位约 200 ms；最后一行「FLV 比裸码流早」在 100～300 ms 之间（一个帧间隔，含两次起进程的时间差）。写计划时用软件编码验过同样的现象（见「已核实的事实」）。
- FLV 一帧都没有或报「不是预期的 FLV」：把 `stderr_tail` 记下，**停下汇报**（退路在规格 6.2：别的带长度的封装）。
- 早出来的量明显小于一个帧间隔：ffmpeg 没有逐帧写出，记下，FLV 不做默认。

- [ ] **Step 3: 留存的码流和回放不受影响**

虚拟屏上先放好测试图（`measure chart`，另开窗口），再用对比工具定时跑 20 秒并留存码流（不用手按 Ctrl+C）：

Run: `python ..\.superpowers\m3\ab.py rec --latency 0 --still 20 --video 0 --no-restore -- --mode native --capture <路径> --container flv --record`
Run: `..\bin\ffprobe.exe -v error -count_frames -select_streams v:0 -show_entries stream=profile,color_range,color_space,nb_read_frames -of default=nw=1 ..\.superpowers\m3\dumps\epoch-current.h264`
Run: `python -m usbscreen measure replay --file ..\.superpowers\m3\dumps\epoch-current.h264 --size 2048x1536 --fps 60 --minutes 0.5`
Expected: ffprobe 读到 `color_range=tv`、`color_space=bt709`，帧数约 1900（32 秒）；回放 30 秒解码帧率中位 60、解码错误 0。`ab-rec-*.log` 的 `iPad {…}` 行里 `vt_matrix` 仍是 `ITU_R_709_2`。看完删掉 `dumps` 目录，关掉测试图。

- [ ] **Step 4: 写记录并提交**

Run: `git add docs/notes/step2-m3-experiments.md`
Run: `git commit -m "M3 experiments: dts warning with both containers; FLV hands each frame over one frame interval earlier" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 10: 【主控】截屏路径和封装一起比：延迟、节奏、占用；判谁做默认

不派给实施者。依赖任务 9。一组交替对比，约 50 分钟。结果写进实验记录第 5 节（5.1）。

**Files:**
- Modify: `docs/notes/step2-m3-experiments.md`（第 5.1 节）

**Interfaces:**
- Produces: 给任务 16 的结论：`截屏路径 = vpp 或 cpu709`；`封装 = flv 或 h264`。后面任务把这两项合写作 `<定下的>`。

- [ ] **Step 1: 三种组合交替各两遍**

每行一轮：`python ..\.superpowers\m3\ab.py <标签> --latency 200 --still 60 --video 90 --no-restore -- --mode native <参数>`。按表走一圈再走第二圈（标签后缀 `-1`、`-2`），不要同一种连跑两遍：

| 标签 | 参数 |
|---|---|
| `c7-h264` | `--capture cpu709 --container h264`（现在的默认，对照） |
| `vpp-h264` | `--capture vpp --container h264` |
| `vpp-flv` | `--capture vpp --container flv` |

再补三轮各一遍：

| 标签 | 参数 | 看什么 |
|---|---|---|
| `c7-flv` | `--mode native --capture cpu709 --container flv`，`--latency 0 --still 30 --video 30` | 只看 `fps_min` 和电脑每秒帧数：应当仍是 60 上下。FLV 下 ffmpeg 默认不补帧，任务 3 给没指定帧同步的路径显式写了 `-fps_mode cfr`，这里核它在 `h264_amf` 上起作用；掉到 30 多就是没起作用，**停下汇报** |
| `smooth-vpp-flv` | `--mode smooth --capture vpp --container flv` | smooth 模式同样评估 |
| `smooth-c7-h264` | `--mode smooth --capture cpu709 --container h264`（去掉 `--no-restore`，跑完恢复日常副屏） | smooth 的对照 |

占用：`vpp-flv-1` 放视频时，用里程碑 2 的采样脚本（`.superpowers/cpu-sample.ps1`）记 ffmpeg 和 python 各占几核。

- [ ] **Step 2: 判定并写记录**

截屏路径（native 用三种组合里前两行比；smooth 用补的两轮比，只有一遍，差距要超过任务 1 量到的噪声底才算）：

| 条件 | 结论 |
|---|---|
| 任务 2.1 颜色关卡通过；放视频段电脑每秒帧数最少 ≥ 58；翻转→显示中位两遍都不高于 `c7-h264` 的两遍 | `vpp` 可以做默认 |
| 颜色不过 | 保持 `cpu709`；`vpp` 留在表里不做默认，条目的 `color` / `tag` 改成 `(0, 0)` / `None`（任务 16） |
| 帧数不够或延迟反而高 | 保持 `cpu709`，数字写进记录；`vpp` 留作可选 |
| native 和 smooth 结论不一样 | **停下汇报**（`CAPTURE` 现在是两种模式共用的一个值，要分开得改代码） |

封装（`vpp-flv` 对 `vpp-h264`）：

| 条件 | 结论 |
|---|---|
| 任务 9 第 2、3 步都符合预期；「翻转→编码输出」中位两遍都更低（预期低约一个帧间隔，16 ms 上下）；解码错误、重新对齐、要完整帧都是 0 | `封装 = flv` |
| 其余 | `封装 = h264`，差在哪写进记录 |

Run: `git add docs/notes/step2-m3-experiments.md`
Run: `git commit -m "M3 experiments: capture path and container compared in alternation" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 11: （已并入任务 2.0）

补帧的实验和 `vpp` 的出帧数是同一次 `flvprobe` 跑出来的，合在任务 2.0 里做，结论写在实验记录第 4 节。这里不再有步骤，编号留着，免得后面的任务号都跟着变。

---

### Task 12: 【主控】编码器参数和解释器切换间隔

不派给实施者。依赖任务 4（`--switch-ms`、往返两程）和任务 10 的 `<定下的>`（即 `--capture … --container …`）。结果写进实验记录第 5.2 节。

**Files:**
- Modify: `docs/notes/step2-m3-experiments.md`（第 5.2 节）

**Interfaces:**
- Produces: 给任务 16 的结论：`ENC_ARGS 末尾加不加 -async_depth 1 -latency 1`；`SWITCH_MS = None 或 1`。

- [ ] **Step 1: 三种各两遍，交替跑**

默认编码参数是 `-usage ultralowlatency -profile:v high -rc cbr -b:v 25M -maxrate 30M -frame_skipping 0 -filler_data 0`（下面写作 `<默认>`）。每一行是一轮 `python ..\.superpowers\m3\ab.py <标签> --latency 200 --still 60 --video 90 --no-restore -- --mode native <定下的> …`，最后一轮去掉 `--no-restore`：

| 标签 | 多带的参数 |
|---|---|
| `enc-base-1`、`enc-base-2` | 无 |
| `enc-low-1`、`enc-low-2` | `--enc-args "<默认> -async_depth 1 -latency 1"`（两项合在一起测；有收益再决定要不要拆开看是谁的功劳） |
| `sw1-1`、`sw1-2` | `--switch-ms 1` |

顺序按 base、low、sw1 走一圈，再走第二圈。

- [ ] **Step 2: 判定（每个候选单独判）**

留下的条件，四条都要满足：

1. 翻转→显示中位：候选的两遍都比对照的两遍低，且两遍均值低至少 3 ms（任务 1 量过噪声底，比它小的差不算）。
2. 翻转→显示 95% 不升。
3. 放视频段电脑每秒帧数最少 ≥ 58，恰好一帧不比对照低 0.01 以上。
4. 解码错误、重新对齐、要完整帧都是 0。

`--switch-ms 1` 另看一项：钩子回调自身耗时 99%（`hook_cb_us_p99`）不升、仍 ≤ 2000 µs。它对心跳有没有用不在这里判（每秒一条心跳，样本太少），留给任务 13 第 6 步用密集心跳量。在这里它留下的条件是上面第 1～4 条；不满足第 1 条但满足 3、4 条和钩子那一项时记「对延迟无收益、无害」，任务 13 第 6 步可能还要用它。

不满足的不留，记「无收益」和数字。`-async_depth 1` 里程碑 2 试过一次（恰好一帧 0.57，当时帧还是成对的，也没量延迟），这次的数单独写一句对照。

Run: `git add docs/notes/step2-m3-experiments.md`
Run: `git commit -m "M3 experiments: encoder low-latency options and interpreter switch interval, A/B with repeats" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 13: 【主控】装新包；显示方式上机比；查心跳往返为什么变慢

不派给实施者。依赖任务 5～8 的包和任务 10、12 的结论。装包可能要使用者在 iPad 上点一下信任：**从这一任务起允许等到使用者在场再做**，前面的任务不受影响。装好之后全程自动跑，约 60 分钟，期间使用者不能用副屏。结果写进实验记录第 6、7 节。

**Files:**
- Modify: `docs/notes/step2-m3-experiments.md`（第 6、7 节）

**Interfaces:**
- Consumes: 任务 8 的 IPA；`ab.py`；`<定下的>` = 任务 10、12 定下的 `--capture … --container …`（加上留下来的编码参数）。
- Produces: 给任务 16 的结论：`DisplayOptions.standard = (哪种, 排几帧)`；心跳的判定结果（走任务 14、任务 16 的 `SWITCH_MS`，或不改）；要不要派任务 15。

- [ ] **Step 1: 装包，确认是新包**

从任务 8 那次 CI 的产物下载 `USBSecondScreen-ipa`，解出的 IPA 放到 `.superpowers\ipa\USBSecondScreen.ipa`。设备号运行时取，不写死：

Run: `pymobiledevice3 usbmux list`（取里面的设备标识，下面写作 `<设备号>`）
Run: `plumesign.exe sign -p .superpowers\ipa\USBSecondScreen.ipa --apple-id --register-and-install --udid <设备号>`
装完第一次打开可能要使用者在 iPad 的「设置 → 通用 → 设备管理」里点信任；点不了就等他在场。
起一次日常副屏，看握手日志里 `'build': '<任务 8 的提交号>'`。
App 的包名带签名时加的后缀，用 `pymobiledevice3 apps list` 查，不写进仓库；远程拉起用 `pymobiledevice3 developer dvt launch <包名>`。

- [ ] **Step 2: 默认方式下新包和旧包对得上**

Run: `python ..\.superpowers\m3\ab.py new-default --latency 100 --still 60 --video 90 --no-restore -- --mode native`（参数和任务 1 的 `base-native` 一样：cpu709、裸码流，握手里不带显示选项）
Expected: `display` 是 `layer/2`；恰好一帧、卡顿秒数和 `base-native` 在噪声范围内；**编码输出→显示比 `base-native` 高，高出的量约等于 `present_lead_ms_median`**（口径从「交给图层」换成了「目标显示时刻」；按节拍显示时这个差接近一个刷新周期）。把「新口径 − present_lead ≈ 旧口径」这一行算式写进记录，之后的表都用新口径。
对不上（恰好一帧明显变差、`display` 不是 `layer/2`、没有 `present_lead_ms`）：先查任务 7 的改动，不往下做。

- [ ] **Step 3: 另外三条显示路径各跑一轮短的：能不能用、颜色、主线程负担**

带内数字分不出这几条路径谁上屏更早：按节拍显示的四种，回报里的「提交显示」填的都是同一个刷新回调给的目标时刻，谁在系统里多排了一帧带内看不见。所以这三条只看可用性，不进延迟的比较；**路径之间真实的上屏先后留给里程碑 5 用相机量**，记录里写明这一句。

顺序：`metal`（里程碑 7 必须用它，优先）、`timed`、`contents`（可选，时间不够就不测，记「未测」）。每条一轮：

Run: `python ..\.superpowers\m3\ab.py p-metal --latency 0 --still 30 --video 60 --no-restore -- --mode native <定下的> --display metal --queue 2`
接着不停副屏的话截不了图，所以另起一次副屏（同样的参数，`python -m usbscreen run …`）截图量颜色和线对，截完停掉：
Run: `python ..\.superpowers\ipad_shot.py ..\.superpowers\shots\m3-metal.png --mode native`
Run: `python ..\.superpowers\shot_colors.py ..\.superpowers\shots\m3-metal.png 2048 1536`
Run: `python ..\.superpowers\shot_metrics.py ..\.superpowers\shots\m3-metal.png`

| 看到的 | 结论 |
|---|---|
| `display` 一列是 `layer/2` 而不是请求的那种 | 这条路径在这台设备上没建起来。原因在同一份日志的 `iPad {…}` 行里：找 `display_error`（着色器编不过、纹理建不起来等，原文照抄进记录）。`metal` 不可用必须查到原因，`contents` 不可用记一句即可 |
| `display` 对，但 `display_error` 反复出现，或解码帧率正常而画面是黑的、花的、比例不对 | 记「不可用」和现象、`display_error` 原文 |
| `display` 对；解码帧率中位 60；色条每通道差 ≤ 8、灰阶每级差 ≤ 6、1 像素线对三项 ≥ 95%；`tick_ms_max` 不比 `layer/2` 那一轮高出 4 ms 以上 | 可用。记下恰好一帧、`tick_ms_max`、解码帧率，和 `layer/2` 并排 |
| 颜色或线对不达标 | 记数字；可用但不能当默认 |

设计第 14 节第 13 项（4:2:0 的画面能不能直接当图层内容）测了 `contents` 就有答案，写进记录。

- [ ] **Step 4: 三种取法完整比：立即显示、按节拍排 1 帧、按节拍排 2 帧**

三轮，每轮约 6 分钟，走两圈（标签后缀 `-1`、`-2`）：

`python ..\.superpowers\m3\ab.py d-<名字> --latency 200 --still 60 --video 120 --no-restore -- --mode native <定下的> --display <方式> --queue <深度>`

| 名字 | `--display` | `--queue` |
|---|---|---|
| `imm` | `immediate` | （不写） |
| `layer1` | `layer` | 1 |
| `layer2` | `layer` | 2 |

每轮先看 `display` 一列是不是请求的那种。把这三种的「静止」「放视频」两行和带内延迟整理成一张表，贴进记录第 6 节。

- [ ] **Step 5: 选**

按下面的顺序定，不凭印象：

1. **合格** = 两圈里静止段和放视频段的恰好一帧都 ≥ 0.99、`stall_per_10min` 都 ≤ 1、解码错误 0。
2. 合格的里面，取翻转→显示中位（两圈均值）最低的。差不到 3 ms 的算并列，取排队深度小的；`immediate` 和 `layer1` 并列时取 `layer1`（哪一帧在哪个周期上屏是可控的）。
3. 选中的再跑一轮长的确认：`--latency 0 --still 300 --video 300`。两段的恰好一帧仍 ≥ 0.99、整轮 `stall_seconds` ≤ 1 才算数；不行就换下一名。
4. 没有合格的：
   - 排 2 帧的达标、排 1 帧的不达标 → 这是规格 8.2 说要提给使用者的取舍（多垫一帧换节奏）。把两者的延迟差和恰好一帧的差写清楚，带到任务 17 问。
   - 都不达标，且任务 2.0 记下的帧间隔在放视频时明显成团（`< 5 ms` 的间隔超过一成）→ 派任务 15，做完用 `layer1`、`layer2` 加 `--min-gap-ms 13` 重跑第 4 步。
   - 仍不达标 → 取恰好一帧最高的那种做默认，差距写进记录，任务 18 的验收表如实写「未达标」和落在哪。
5. 上屏的路径（系统视频图层、带时刻、图层内容、Metal）本里程碑**不换**：默认仍走系统视频图层（`layer` 或 `immediate`），因为换不换的依据（谁真的更早上屏）带内量不到。第 3 步的可用性结论和 `metal` 的 `tick_ms_max`、恰好一帧单独写一行，里程碑 5 相机复核、里程碑 7 换 Metal 时用。

- [ ] **Step 6: 心跳往返为什么变慢**

平时每秒只有一条心跳，90 秒才 90 个样本，99% 分位就是最慢的那一条，说明不了问题。这一步把心跳间隔临时调到 0.1 秒（`ab.py --ping 0.1`，只在这个进程里改，不动代码），每轮放视频 120 秒约 1200 个样本。带 `--ping` 时「电脑每秒帧数」一列不能看。

四轮：`python ..\.superpowers\m3\ab.py hb-<名字> --latency 0 --still 30 --video 120 --ping 0.1 --no-restore -- --mode native <定下的> …`

| 名字 | 多带的参数 |
|---|---|
| `hb-imm` | `--display immediate` |
| `hb-layer2` | `--display layer --queue 2` |
| `hb-layer2-sw1` | `--display layer --queue 2 --switch-ms 1` |
| `hb-imm-sw1` | `--display immediate --switch-ms 1`（最后一轮去掉 `--no-restore`） |

每轮读放视频段的：往返 90%（`rtt_ms_p90`）、99%、**超过 5 ms 的条数 / 总条数**、上行 99%、下行 99%、`pong_us_max`、`tick_ms_max`。

「明显降」的门槛（两条都满足才算）：往返 99% 降 ≥ 30%，且超过 5 ms 的条数降到一半以下。

| 看到的 | 判断 | 处理 |
|---|---|---|
| `hb-imm` 和 `hb-layer2` 的往返 99% 都 ≤ 5 ms，超过 5 ms 的都不到 1% | 里程碑 2 看到的差别不是显示方式造成的（当时两个数来自不同时段、不同负载、样本也少） | 不改，写进记录 |
| 慢的那些条偏在下行；`pong_us_max` 小（不到 1000 µs）；带 `--switch-ms 1` 的那一轮比不带的「明显降」 | 电脑的控制读线程在等解释器锁 | 任务 16 把 `SWITCH_MS` 设成 1（任务 12 已核过它不拖钩子回调） |
| 慢的那些条偏在上行（上行 99% ≥ 4 ms），`pong_us_max` 小 | iPad 的控制读线程排不上 CPU（A7 只有两个核，解码回调、画面读线程、主线程在抢） | 派任务 14；装包后重跑 `hb-layer2`，看是否「明显降」 |
| `pong_us_max` ≥ 2000 µs | 应答卡在 iPad 这条连接的发送上 | 没有现成的小修：把数字和那几秒的日志带上，**停下汇报** |
| `tick_ms_max` 经常超过 8 ms（`tick_ms_over8_seconds` 占一成以上） | 主线程一个刷新周期里干的活太多，光标也会受影响 | 记下是哪种显示方式；这种方式不能当默认，回第 5 步重选 |
| 都对不上 | | **停下汇报**，不猜 |

修完后的验证数字（同样用 `--ping 0.1` 量：往返 99% ≤ 5 ms、超过 5 ms 的不到 1%）记进第 7 节；没达到也照实写。

Run: `git add docs/notes/step2-m3-experiments.md`
Run: `git commit -m "M3 experiments: display pacing options on device; heartbeat round-trip diagnosis with dense pings" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 14: （条件任务）iPad 控制读线程提高优先级

**只在任务 13 第 6 步判定为「慢在上行」时派。** 没派就跳过，验收记录里写明「未派，原因：…」。

**Files:**
- Modify: `ios/Sources/Server.swift`

**Interfaces:**
- Consumes: 任务 7 之后的 `Server.runControl`。
- Produces: 控制连接的读线程按「界面交互」一级调度。别的线程不动。

- [ ] **Step 1: 实现**

`runControl` 开头加一行调用和两行注释（`pthread_set_qos_class_self_np` 是 Darwin 的接口，`import Foundation` 已经带进来〔未核实，CI 报找不到就加 `import Darwin`〕）：

```diff
diff --git a/ios/Sources/Server.swift b/ios/Sources/Server.swift
--- a/ios/Sources/Server.swift
+++ b/ios/Sources/Server.swift
@@ -263,6 +263,9 @@
     }
 
     private func runControl(_ conn: Connection, _ sid: String, _ peer: [String: Any]) {
+        // 这条线程要及时应答心跳、及时把光标交给主线程：按界面交互一级调度，不让解码回调和画面读线程把它挤到后面
+        // （里程碑 3 实测心跳慢在「电脑发出 → iPad 收到」这一程，见 docs/notes/step2-m3-experiments.md 第 7 节）
+        pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0)
         conn.setReceiveTimeout(seconds: 3)  // 3 秒内控制连接上没收到任何消息就判定断线
         videoGate.lock()  // 等旧画面连接手上那条消息交付完；之后它的消息不再交付
         stateLock.lock()
```

本任务只动 iPad 端：不跑电脑端的全量测试（主控可能正在上机量延迟，Windows 上跑全量会抢 CPU）。

- [ ] **Step 2: 提交并推送，等 CI**

Run: `git add ios/Sources/Server.swift`
Run: `git commit -m "iPad: run the control read thread at user-interactive QoS so heartbeats and cursor are not starved" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`
Run: `git push origin m3-latency`
Expected: CI 两个 job 通过。主控装包后回任务 13 第 6 步重测。

---

### Task 15: （条件任务）电脑端拉开发帧间隔

**只在任务 13 第 5 步走到「都不达标且帧成团」时派。** 没派就跳过。派了之后任务 16 的补丁以本任务之后的文件为底。

道理：编码器在放视频时偶尔两帧挨着出来（主控 12-04 实测 `vpp` 路径放视频时 14% 的间隔小于 5 ms）。iPad 排 2 帧能吸收，代价是多一帧延迟；在电脑这头把挨着的后一帧压到离前一帧至少 13 ms 再发，iPad 就可能用「只留最新」也不丢帧。压的时间只落在成团的帧上。

**Files:**
- Modify: `pc/usbscreen/video.py`
- Modify: `pc/usbscreen/session.py`
- Modify: `pc/usbscreen/__main__.py`
- Modify: `pc/tests/test_video_source.py`
- Modify: `pc/tests/test_main_supervise.py`

**Interfaces:**
- Consumes: 任务 5 之后的 `session.py`、`__main__.py`；任务 3 之后的 `video.py`。
- Produces:
  - `video.spaced(frames, min_gap_s=0.0, clock=…, sleep=…, stamp=None)`：产出 `(帧, 拿到它的时刻)`；时刻在等之前取。
  - `Session(…, min_gap_ms=0.0)`、`run_session(…, min_gap_ms=0.0)`；命令行 `--min-gap-ms`（0～30）。不给就是来了就发，和现在一样。
- 「编码输出」时刻（`t_out`）仍是从 ffmpeg 读到这一帧的时刻，压着的时间算在「编码输出→显示」里。

- [ ] **Step 1: 改测试（先红）**

```diff
diff --git a/pc/tests/test_video_source.py b/pc/tests/test_video_source.py
--- a/pc/tests/test_video_source.py
+++ b/pc/tests/test_video_source.py
@@ -3,6 +3,7 @@
 import time
 import unittest
 
+from usbscreen import video
 from usbscreen.video import VideoSource
 
 SPS = b"\x00\x00\x00\x01\x67\x64"
@@ -53,6 +54,48 @@
         self.assertIsNotNone(s._p.poll())
 
 
+class SpacedTest(unittest.TestCase):
+    """video.spaced：来得太近的帧拉开再交；时刻在等之前取。用假时钟，不真睡。"""
+
+    def run_spaced(self, arrivals, gap):
+        now, slept, out = [0.0], [], []
+
+        def source():
+            for i, t in enumerate(arrivals):
+                now[0] = max(now[0], t)      # 这一帧在 t 时刻才从画面源出来；上一帧压得久的话它早就在等了
+                yield i
+
+        def sleep(s):
+            slept.append(round(s, 4))
+            now[0] += s
+
+        for frame, t in video.spaced(source(), gap, clock=lambda: now[0], sleep=sleep):
+            out.append((frame, round(t, 4), round(now[0], 4)))
+        return out, slept
+
+    def test_zero_gap_never_waits(self):
+        out, slept = self.run_spaced([0, 0.003, 0.033, 0.036], 0)
+        self.assertEqual(slept, [])
+        self.assertEqual([o[2] for o in out], [0, 0.003, 0.033, 0.036])
+
+    def test_pairs_are_pulled_apart_and_even_frames_are_untouched(self):
+        out, slept = self.run_spaced([0, 0.003, 0.033, 0.036, 0.0667, 0.0834], 0.013)
+        self.assertEqual(slept, [0.01, 0.01])                                   # 只有成对里的后一帧被压
+        self.assertEqual([o[2] for o in out], [0, 0.013, 0.033, 0.046, 0.0667, 0.0834])
+        self.assertEqual([o[1] for o in out], [0, 0.003, 0.033, 0.036, 0.0667, 0.0834])   # 时刻是拿到帧的时刻，不含压的时间
+
+    def test_a_burst_drains_at_the_minimum_gap_without_dropping(self):
+        out, slept = self.run_spaced([0, 0, 0, 0.1], 0.013)
+        self.assertEqual([o[0] for o in out], [0, 1, 2, 3])
+        self.assertEqual([o[2] for o in out], [0, 0.013, 0.026, 0.1])
+
+    def test_stamp_defaults_to_the_clock_and_can_be_replaced(self):
+        got = list(video.spaced(iter("ab"), 0, clock=lambda: 5.0))
+        self.assertEqual(got, [("a", 5.0), ("b", 5.0)])
+        got = list(video.spaced(iter("a"), 0, stamp=lambda: 123))
+        self.assertEqual(got, [("a", 123)])
+
+
 def _flv_tag(kind, body):
     return bytes([kind]) + len(body).to_bytes(3, "big") + bytes(7) + body + (11 + len(body)).to_bytes(4, "big")
 
```

```diff
diff --git a/pc/tests/test_main_supervise.py b/pc/tests/test_main_supervise.py
--- a/pc/tests/test_main_supervise.py
+++ b/pc/tests/test_main_supervise.py
@@ -306,6 +306,15 @@
         self.assertEqual(self.calls[0][1]["hello_extra"], {"queue": 2})
         self.assertTrue(any(l.startswith("显示方式 默认，排队 2") for l in self.logs), self.logs)
 
+    def test_min_gap_reaches_the_session_only_when_given(self):
+        self.go()
+        self.assertNotIn("min_gap_ms", self.calls[0][1])
+        self.setUp()
+        self.a.min_gap_ms = 13.0
+        self.go()
+        self.assertEqual(self.calls[0][1]["min_gap_ms"], 13.0)
+        self.assertIn("相邻两帧最少隔 13 ms 再发", self.logs)
+
     def test_switch_changes_display_mode_then_looks_up_the_new_rect(self):
         self.a.mode, self.a.switch = "native", True
         order = []
```

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 435 tests`，`FAILED (errors=5, skipped=10)`

- [ ] **Step 2: 实现**

```diff
diff --git a/pc/usbscreen/video.py b/pc/usbscreen/video.py
--- a/pc/usbscreen/video.py
+++ b/pc/usbscreen/video.py
@@ -334,6 +334,24 @@
                 pass
 
 
+def spaced(frames, min_gap_s=0.0, clock=time.perf_counter, sleep=time.sleep, stamp=None):
+    """把画面源交出的帧拉开：相邻两帧交出去的间隔不小于 min_gap_s，来得太近的后一帧压一压再交。
+
+    产出 (帧, 从画面源拿到它的时刻)；时刻用 stamp() 取（不给就是 clock()），在等之前取，压着的时间不算进「编码输出」。
+    min_gap_s 为 0 时不等，和直接遍历一样。只拉开、不丢帧：平均帧间隔比 min_gap_s 大，压出来的延迟不会越积越多。
+    """
+    stamp = stamp or clock
+    last = None
+    for frame in frames:
+        t = stamp()
+        if min_gap_s > 0 and last is not None:
+            wait = last + min_gap_s - clock()
+            if wait > 0:
+                sleep(wait)
+        last = clock()
+        yield frame, t
+
+
 SPIN_S = 0.002  # 回放：粗等到截止前这么久，剩下的用短自旋补齐（Windows 的睡眠粒度太粗）
 
 
```

```diff
diff --git a/pc/usbscreen/session.py b/pc/usbscreen/session.py
--- a/pc/usbscreen/session.py
+++ b/pc/usbscreen/session.py
@@ -24,8 +24,9 @@
 
     def __init__(self, ctl, open_conn, video_cmd, log, *, session_id, build="dev",
                  source_factory=video.VideoSource, size=(1600, 1200), tap=None, probe=None,
-                 fps_top=60, adaptive_fps=True, color=(0, 0)):
+                 fps_top=60, adaptive_fps=True, color=(0, 0), min_gap_ms=0.0):
         self.ctl, self.open_conn, self.video_cmd, self.log = ctl, open_conn, video_cmd, log
+        self.min_gap_s = min_gap_ms / 1000   # 相邻两帧发出的最小间隔；0 是来了就发
         self.session_id, self.build, self.source_factory, self.size = session_id, build, source_factory, size
         self.tap = tap if tap is not None else video.StreamTap(None)
         self.probe = probe
@@ -255,8 +256,7 @@
             if cut is None:
                 self.tap.start_epoch()
                 sender.start()
-                for au in src.frames():
-                    t_out = now_us()
+                for au, t_out in video.spaced(src.frames(), self.min_gap_s, stamp=now_us):
                     if self._cut is not None or self.ctl.stop.is_set():
                         break
                     sps, pps, slices, idr = video.split_frame(au)
@@ -350,7 +350,7 @@
 
 def run_session(open_conn, video_cmd, rect, log, *, hook=None, source_factory=video.VideoSource,
                 size=(1600, 1200), build="dev", tap=None, probe=None, current_pos=None,
-                fps_top=60, adaptive_fps=True, color=(0, 0), hello_extra=None):
+                fps_top=60, adaptive_fps=True, color=(0, 0), hello_extra=None, min_gap_ms=0.0):
     """连上 iPad 跑一次会话，直到控制连接结束。
 
     open_conn()：返回一条连到 iPad 27100 端口的新连接（控制连接和每个世代的画面连接都用它开）。
@@ -358,6 +358,7 @@
     fps_top：这种模式的最高帧率（smooth、native 都是 60）；adaptive_fps=False 时帧率永远不变（回放实验用）。
     color：画面配置消息里的 (色彩矩阵, 范围)。
     hello_extra：并进控制连接握手的可选字段（显示方式 display、排队深度 queue）；画面连接的握手不带。
+    min_gap_ms：相邻两帧发出的最小间隔（毫秒）；0 是来了就发。
     current_pos(rect)：返回当前鼠标位置 (x, y, 是否在虚拟屏内) 或 None；连上后先发一次，iPad 不用等鼠标动才有光标。
     不给 hook 时它和钩子一起取自 cursor 模块；给了 hook（测试）就只在显式给了 current_pos 时才取。
     返回值："old-app"（iPad 上是没有握手的旧版 App）、"version"（协议版本不一致）、
@@ -381,7 +382,7 @@
     ctl = control.ControlChannel(sock, reader, pending, log, {}, SecondStats())
     s = Session(ctl, open_conn, video_cmd, log, session_id=session_id, build=build,
                 source_factory=source_factory, size=size, tap=tap, probe=probe,
-                fps_top=fps_top, adaptive_fps=adaptive_fps, color=color)
+                fps_top=fps_top, adaptive_fps=adaptive_fps, color=color, min_gap_ms=min_gap_ms)
     if hook is None:
         from . import cursor  # 延迟导入：cursor 在导入时要用 ctypes.windll，非 Windows 上会失败
         hook = cursor.run_hook
```

```diff
diff --git a/pc/usbscreen/__main__.py b/pc/usbscreen/__main__.py
--- a/pc/usbscreen/__main__.py
+++ b/pc/usbscreen/__main__.py
@@ -144,6 +144,9 @@
         extra = {"fps_top": mode.fps, "color": video.path_color(capture)}  # 回退可能改了 mode，循环之后再取
     else:
         video_cmd = lambda fps: fps  # 回放：「命令」就是帧率，交给 FileSource
+    if getattr(a, "min_gap_ms", None):
+        extra["min_gap_ms"] = a.min_gap_ms
+        log(f"相邻两帧最少隔 {a.min_gap_ms:g} ms 再发")
     if hello_extra:
         extra["hello_extra"] = hello_extra
         log(f"显示方式 {hello_extra.get('display', '默认')}，排队 {hello_extra.get('queue', '默认')}（握手里告诉 iPad；实际生效的看 iPad 统计里的 display）")
@@ -349,6 +352,8 @@
                          "timed 按节拍且帧带显示时刻；contents 直接设图层内容；metal 自己画")
     ap.add_argument("--queue", type=int, choices=list(protocol.QUEUES),
                     help="按节拍显示时最多排几帧（对比实验用）：1 只留最新，2 多垫一帧")
+    ap.add_argument("--min-gap-ms", type=float,
+                    help="相邻两帧发出的最小间隔，毫秒（实验用；60 帧时试 13）。不写是来了就发")
     ap.add_argument("--switch-ms", type=float,
                     help="解释器线程切换间隔，毫秒（实验用，0.1～100；不写用 SWITCH_MS，再没有就是 Python 默认的 5）")
     ap.add_argument("--scale", type=int, help="measure chart：虚拟屏的 Windows 缩放百分比（不写就读系统当前值）")
@@ -381,6 +386,8 @@
         offline.screen(a.ffmpeg, ffprobe, a.ref, a.out, a.fps, size, capture, matrix, full, names=names)
         return
     a.switch = not a.keep_display
+    if a.min_gap_ms is not None and not 0 <= a.min_gap_ms <= 30:
+        ap.error("--min-gap-ms 在 0～30 之间")
     if a.switch_ms is not None and not 0.1 <= a.switch_ms <= 100:
         ap.error("--switch-ms 在 0.1～100 之间")
     apply_switch_interval(a.switch_ms)
```

- [ ] **Step 3: 全量测试**

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 435 tests`，`OK (skipped=10)`
Run（Windows）: 同上
Expected: `Ran 435 tests`，`OK`

- [ ] **Step 4: 提交**

Run: `git add pc/usbscreen/video.py pc/usbscreen/session.py pc/usbscreen/__main__.py pc/tests/test_video_source.py pc/tests/test_main_supervise.py`
Run: `git commit -m "PC: optional minimum gap between sent frames to pull apart frames the encoder emits back to back" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 16: 把结论落成默认值；更新测量手册

**派发条件：** 任务 2.0、2.1、9、10、12、13 的结论都有了（任务 14、15 派了的话也已完成）。主控派发前把下表「定成什么」一列填上，实施者照填好的值改。

**Files:**
- Modify: `pc/usbscreen/video.py`
- Modify: `pc/usbscreen/__main__.py`
- Modify: `ios/Core/Sources/USBScreenCore/DisplayOptions.swift`
- Modify: `ios/Core/Tests/USBScreenCoreTests/CoreTests.swift`
- Modify: `pc/tests/test_video_cmd.py`、`pc/tests/test_stream.py`、`pc/tests/test_main_supervise.py`
- Modify: `docs/notes/step2-measure-procedures.md`

**Interfaces:**
- Consumes: 实验记录第 2～7 节的结论。
- Produces: 不带任何实验参数启动时就是选定的组合；测量手册里有这套对比的做法。

| 默认值 | 在哪 | 定成什么（主控填） | 依据 |
|---|---|---|---|
| 截屏路径 | `video.CAPTURE` | `"vpp"` 或保持 `"cpu709"`：____ | 任务 2.1、任务 10 第 2 步 |
| `vpp` 的滤镜尾部、色彩、标记 | `video.CAPTURES["vpp"]` | 尾部 ____；`color` / `tag` 保持 `(1, 0)` / `COLOR_TAG`，或颜色不过时改 `(0, 0)` / `None`：____ | 任务 2.0、2.1、任务 9 第 1 步（dts 的处理） |
| 输出封装 | `video.CONTAINER` | `"flv"` 或保持 `"h264"`：____ | 任务 9 第 2、3 步、任务 10 第 2 步 |
| 编码参数 | `video.ENC_ARGS` | 末尾加 ____（没有留下的就不动） | 任务 12 第 2 步 |
| 解释器切换间隔 | `__main__.SWITCH_MS` | `None` 或 `1`：____ | 任务 12 第 2 步、任务 13 第 6 步 |
| 离线筛选默认用哪条路径 | `__main__.py` 的 `offline` 分支 | 跟着 `video.CAPTURE`，或固定 `"cpu709"`：____ | 任务 2.1 第 1 步 |
| iPad 默认显示方式 | `DisplayOptions.standard` | `DisplayOptions(kind: .layer 或 .immediate, queue: __)`：____（上屏路径本里程碑不换） | 任务 13 第 5 步（要问使用者的那种情况，等任务 17 之后再派本任务） |

- [ ] **Step 1: 改常量和它旁边的注释**

每个常量旁边的注释写明：定成这个值的实测数字（一句）和出处（`docs/notes/step2-m3-experiments.md` 第几节）。`CAPTURE` 那行现有的注释讲的是 cpu709 为什么当过默认，挪到 `CAPTURES["cpu709"]` 条目上，不要删。保持不变的常量不动。

离线筛选那一行：`CAPTURE` 改成了 `"vpp"`、而任务 2.1 第 1 步记下「offline 下 vpp 不通」（文件输入 `hwupload` 之后进不了 `vpp_amf`）时，`offline` 不带 `--capture` 就会全部失败。这时把 `main()` 里 `offline` 分支的 `capture = a.capture or video.CAPTURE` 改成 `capture = a.capture or "cpu709"`（`--paths` 那一支不用动，它本来就逐条试），旁边注明原因；`test_offline.py` 的 `test_defaults_follow_the_capture_path` 跟着改期望。offline 下 vpp 能通就不动。

- [ ] **Step 2: 改测试**

改了哪个常量就改盯着它的断言。原则：**讲默认值的用例改期望；讲别的事的用例，把它依赖的那个默认值显式写出来**（给 `ffmpeg_cmd` 传 `capture=` / `container=`，或 `mock.patch.object(video, "CONTAINER", "h264")`），不动它要测的东西。

写计划时试过把 `CAPTURE` 改成 `"vpp"`、`CONTAINER` 改成 `"flv"`：430 个用例里下面 16 个变红，逐个处理（只改了其中一个常量时，红的是其中一部分，以实际跑出来的为准）：

| 用例 | 怎么改 |
|---|---|
| `test_video_cmd`：`test_cmd_contains_capture_and_low_latency_encode`、`test_defaults_are_the_m2_choice` | 讲默认值：期望换成新默认的完整命令（后者改名 `test_defaults_are_the_m3_choice`） |
| `test_video_cmd`：`test_container_default_is_read_at_call_time_and_checked` | 讲默认值：默认断言换成新值，里面打补丁的方向反过来 |
| `test_video_cmd`：`test_module_defaults_are_read_at_call_time`、`test_colour_config_and_stream_tag_come_from_the_path_together`、`test_enc_args_replace_rate_control_block_only`、`test_vpp_path_stays_on_the_gpu_and_passes_frames_through`、`test_bgra_path_hands_bgra_to_the_encoder`、`test_paths_are_the_four_that_work_and_never_draw_the_mouse` | 讲别的事：显式用 `container="h264"`（它们断言了 `dump_extra`、`-f h264`，或断言旧路径的命令里没有 `-fps_mode`——FLV 下会多出 `-fps_mode cfr`） |
| `test_stream`：`test_no_periodic_keyframes_and_fps_parameter` | 讲别的事（不发周期关键帧、帧率参数）：显式传 `capture="cpu709"`、`container="h264"` |
| `test_main_supervise`：`test_session_gets_size_build_tap_and_fps_aware_command`、`test_native_mode_finds_2048x1536_and_runs_session_at_60`、`test_container_reaches_the_ffmpeg_command_and_the_mode_line` | 讲默认值怎么传到会话：期望换成新默认（滤镜图、`-bsf:v`、日志里的路径名和封装） |
| `test_main_supervise`：`test_capture_and_enc_args_reach_the_ffmpeg_command` | 讲别的事：`self.a.container = "h264"` |
| `test_main_supervise`：`test_scale_is_logged_with_a_hint_when_it_differs_from_the_mode`、`test_smooth_scale_note` | 行尾的 `，封装 h264` 换成新默认 |

`SWITCH_MS` 改成 1 时：`SwitchIntervalTest.test_default_leaves_the_interpreter_alone` 改成断言默认会设 0.001 并记一行日志。
`ENC_ARGS` 加了参数时：`test_defaults_are_…` 的期望跟着加；`test_offline.py` 的 `test_default_encoder_args_are_the_screened_high_25m_candidate` 断言的是 `ENC_ARGS == CANDIDATES["high_25m"] + _ALWAYS`，改成 `ENC_ARGS[:len(…)] == …` 并另断言多出来的那几项。
`DisplayOptions.standard` 改了时：`DisplayOptionsTests` 里 `testStandardIsThePacedLayerWithTwoFrameQueue` 改名改期望；`testEachFieldFallsBackOnItsOwn` 里凡是写 `.layer`、`queue: 2` 当默认的地方换成 `DisplayOptions.standard.kind` / `.queue`。

- [ ] **Step 3: 测量手册**

`docs/notes/step2-measure-procedures.md` 末尾加两节（`<…>` 处按实际填）：

```markdown
## 12. 对比实验一键跑（里程碑 3 起）

改了截屏、编码、封装、显示方式里的任何一项，都用同一个流程量前后：停日常副屏 → `measure latency` 200 次翻转 → 静止 60 秒 → Edge 在虚拟屏全屏放 1080p 视频 90 秒 → 恢复日常副屏。
工具是 `.superpowers\m3\ab.py`（不在仓库里；虚拟屏的位置它自己现查，测试视频和 Edge 配置目录的位置是写死的，换了机器先改）。

    python ..\.superpowers\m3\ab.py <标签> --latency 200 --still 60 --video 90 -- --mode native <要比的参数>

- 结果追加到 `.superpowers\m3\ab.tsv`，每轮两行（静止、放视频）。各段按日志行号截，跨零点不受影响。
- 查心跳往返加 `--ping 0.1`（心跳间隔临时改成 0.1 秒，样本多十倍）：看 `rtt_ms_p90`、99% 和「超过 5 ms 的条数 / 总条数」；这时「电脑每秒帧数」一列不能看。
- 要比的参数：`--capture`（截屏路径）、`--container`（封装）、`--enc-args`（编码参数）、`--display` 和 `--queue`（iPad 怎么显示、排几帧）、`--switch-ms`（解释器线程切换间隔）。
- **同一组参数两遍的翻转→显示中位能差 <任务 1 量到的噪声底> ms。** 判「有没有收益」要对照和候选交替各跑两遍，候选两遍都更好、均值差至少 3 ms 才算。
- 数「每秒真实新画面」用 `.superpowers\m3\flvprobe.py`，必须带 `-fps_mode passthrough`（ffmpeg 默认会按固定帧率补重复帧，补出来的也算一帧，会骗人）。

## 13. 口径变化（里程碑 3 起）

- 帧回报里的「提交显示」时刻从「交给图层的那一刻」改成了**目标显示时刻**（下一个刷新时刻）。所以「编码输出→提交显示」「翻转→提交显示」比里程碑 1、2 的同名数字大，大出来的量是汇总里的「交给图层→目标显示时刻」（按节拍显示时约一个刷新周期，立即显示时平均约半个）。和旧数字比：旧口径 ≈ 新口径 − 这一项。
- 按节拍显示的几条上屏路径（系统视频图层、带时刻、图层内容、Metal）回报的都是同一个刷新回调给的目标时刻，**带内数字分不出它们谁更早上屏**，要比得用相机。
- iPad 每秒统计里的 `display` 是实际生效的显示方式；和请求的不一样，说明那种方式在这台设备上建不起来，已退回系统视频图层；原因在同一行的 `display_error` 里。
- 心跳往返拆成了上行（电脑发出→iPad 收到）和下行。两程是按对时偏移换算的，单条不准，只看慢的那些偏在哪一程。
```

- [ ] **Step 4: 全量测试**

Run: `python3 -m unittest discover -s pc/tests -t pc 2>&1 | tail -3`
Expected: `Ran 430 tests`（派过任务 15 则是 435），`OK (skipped=10)`；用例数不变（只改期望，不加不减）
Run（Windows）: 同上
Expected: 同样的总数，`OK`

- [ ] **Step 5: 提交并推送，等 CI**

Run: `git add pc/usbscreen/video.py pc/usbscreen/__main__.py pc/tests/test_video_cmd.py pc/tests/test_stream.py pc/tests/test_main_supervise.py docs/notes/step2-measure-procedures.md`（改了 iPad 默认值再加 `ios/Core/Sources/USBScreenCore/DisplayOptions.swift ios/Core/Tests/USBScreenCoreTests/CoreTests.swift`；改了 `ENC_ARGS` 再加 `pc/tests/test_offline.py`）
Run: `git commit -m "Defaults after the M3 experiments: capture path, container, encoder args, switch interval, iPad display path" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`
Run: `git push origin m3-latency`
Expected: 改了 iPad 默认值时 CI 两个 job 通过，主控装这个包；没改就不用装。

---

### Task 17: 【主控 + 使用者】用新默认值用一段时间，使用者说顺不顺

**Files:**
- Modify: `docs/notes/step2-m3-experiments.md`（第 8 节）

- [ ] **Step 1: 主控换上新默认**

日常副屏用任务 16 之后的代码重启（`python -m usbscreen run --mode native --ffmpeg ..\bin\ffmpeg.exe`，不带任何实验参数）。看启动日志：`模式 native：…，截屏路径 <定下的>，…，封装 <定下的>`；`iPad {…}` 里的 `display` 是定下的那种。

- [ ] **Step 2: 使用者正常用（至少半小时，含滚网页、拖窗口、放一段视频）**

只问使用者三件事，原话记下：

1. 滚动、拖窗口、放视频，比昨天顺了、差不多、还是差了？
2. 鼠标跟手有没有变化？
3. 有没有新出现的毛病（闪、撕裂、颜色不对、偶尔一顿）？

任务 13 第 5 步留下了「多垫一帧换节奏」的取舍时，在这里一并问：把两种各用 10 分钟（主控切），给他看两行数字（延迟差多少毫秒、恰好一帧各多少），请他选。选完再派任务 16。

- [ ] **Step 3: 记录并提交**

使用者说差了或有新毛病：对着那段时间的日志（`summarize`）找是哪一项，回到对应的任务；找不到就**停下汇报**。

Run: `git add docs/notes/step2-m3-experiments.md`
Run: `git commit -m "M3: user feedback on the new defaults" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`

---

### Task 18: 【主控 + 使用者】验收

**Files:**
- Create: `docs/notes/step2-m3-acceptance.md`

- [ ] **Step 1: 确认被测版本**

电脑端 `m3-latency` 分支最新提交，全量测试两个平台都过；iPad 握手日志里的构建号是最后一次装的包。

- [ ] **Step 2: 带内视频延迟（标准：中位 ≤ 50 ms、95% ≤ 70 ms）**

Run: `python ..\.superpowers\m3\ab.py accept-1 --latency 200 --still 60 --video 90 --no-restore -- --mode native`
Run: 再跑两遍（`accept-2`、`accept-3`），再跑一遍 smooth（`accept-smooth`，`-- --mode smooth`，去掉 `--no-restore`）
三遍 native 的翻转→显示中位、95%、99% 和四段分解（`ab-accept-*-latency.txt` 里有）都进验收表；以三遍里居中的那遍判。新口径（目标显示时刻）和旧口径（减去 `present_lead_ms_median`）两个数都写：规格的标准按新口径判，旧口径用来和里程碑 2 的 89.4 ms 比。

- [ ] **Step 3: 显示节奏（标准：恰好一帧 ≥ 99%；≥ 50 ms 卡顿 10 分钟 ≤ 1 次）**

Run: `python ..\.superpowers\m3\ab.py accept-10min --latency 0 --still 300 --video 300 -- --mode native`
Expected: 两段的 `one_frame_tick_ratio` ≥ 0.99；两段 `stall_seconds` 合计 ≤ 1；解码错误、重新对齐、要完整帧都是 0；放视频段电脑每秒帧数最少 ≥ 58。
再取任务 17 里使用者正常用的那半小时日志跑 `python -m usbscreen summarize <日志>`，同样两项也写进表（真实使用，比自动场景更说明问题）。

- [ ] **Step 4: 钩子回调和心跳（标准：钩子回调自身耗时 99% ≤ 2000 µs；心跳往返 99% ≤ 5 ms）**

从同一份半小时日志的汇总里读 `hook_cb_us_p99`、`rtt_ms_p99`（以及上行、下行 99%）。钩子样本数要过千（使用者动过鼠标）才算数。

- [ ] **Step 5: 回归（截屏路径、封装、显示方式都换了，里程碑 1、2 的验收项抽查）**

- 清晰度：`python -m usbscreen measure fidelity --mode native --ffmpeg ..\bin\ffmpeg.exe` 一次。标准同里程碑 2：停下 0.5 s 正文亮度 PSNR ≥ 40 dB，线对对比度 ≥ 0.8，色条 bt709 有限、偏差 ≤ 3。
- 截图：`ipad_shot.py` 加 `shot_colors.py`，色条差 ≤ 8、灰阶差 ≤ 6。
- 生命周期：远程拉起 App 5 次（`pymobiledevice3 developer dvt launch <包名>`），日志里每次「光标确认」≤ 200 ms、「首帧显示」≤ 700 ms，没有 `-12903` 的完整帧请求。
- 占用：放视频时 ffmpeg 加 python 的核数（`.superpowers/cpu-sample.ps1`），和里程碑 2 的中位 0.83 核并排。
- 【使用者，约 2 分钟】锁屏再解锁 5 次（里程碑 2 没测，远程唤不醒）：每次回来画面和鼠标都恢复，日志里没有解码错误。

- [ ] **Step 6: 没达标的项：差距落在哪，要不要动问题 5**

任何一项没达标，都在验收记录第 4 节写清三件事，不含糊成「接近」：

1. 差多少、落在四段里的哪一段（翻转→编码输出、编码输出→iPad 收完、收完→解码完、解码完→显示），每段现在的中位和「改动前」的中位。
2. 这一段里还剩什么没做、各自能省多少的估计和依据。「翻转→编码输出」里：桌面合成和轮询式截屏的等待是固有的（规格 3.3 估 0～16.7 ms 各一次）；编码器内部排队、ffmpeg 命令行在帧与帧之间的调度，只有把编码器搬进主程序才看得见、控制得了。
3. **问题 5 的检查点。** 如果差距主要在「翻转→编码输出」，而任务 2.0、10、12 已经把命令行上能调的都调过：把上面的数字摆给使用者，说明两条路——甲，按现在的数字收下里程碑 3，这一段留到里程碑 6 的原型一起解决；乙，把里程碑 6 里「编码器进主程序」的原型提前做。**这是问题 5 的范围，由使用者定；计划不预设，主控不代选。** 使用者的原话和日期记进验收记录。

- [ ] **Step 7: 写验收记录并提交**

新建 `docs/notes/step2-m3-acceptance.md`：

```markdown
# 第 2 步里程碑 3「延迟与节奏」验收记录

日期：____
被测版本：电脑端 `m3-latency` 分支 ____；iPad App 构建号 ____。
设备与测法同里程碑 2 验收记录；对比流程见 `docs/notes/step2-measure-procedures.md` 第 12、13 节；数据详见 `docs/notes/step2-m3-experiments.md`。

**结论：____**

## 1. 选定的组合

截屏路径 ____；封装 ____；编码参数 ____；解释器切换间隔 ____；iPad 显示方式 ____（排 __ 帧）。

## 2. 验收表

| 项目 | 标准（设计第 12 节） | 实测 | 结论 |
|---|---|---|---|
| 带内视频延迟 中位（native，目标显示时刻口径） | ≤ 50 ms | 三遍 __ / __ / __ | |
| 带内视频延迟 95% | ≤ 70 ms | __ / __ / __ | |
| 同上，旧口径（和里程碑 2 的 89.4 ms 比） | 记录 | | |
| smooth 模式 中位 / 95% | 记录 | | |
| 恰好一帧新画面的刷新周期占比 | ≥ 0.99 | 自动 10 分钟：静止 __、放视频 __；日常半小时 __ | |
| ≥ 3 个周期无新帧的秒数 | 10 分钟 ≤ 1 | 自动 10 分钟 __；日常折算 __ | |
| 钩子回调自身耗时 99% | ≤ 2000 µs | __（样本 __） | |
| 心跳往返 99%（里程碑 2 转来） | ≤ 5 ms | __（上行 __ / 下行 __） | |
| 解码错误 / 重新对齐 / 要完整帧 | 0 | | |
| 清晰度回归（PSNR / 线对 / 色条） | ≥ 40 dB / ≥ 0.8 / 偏差 ≤ 3 | | |
| 生命周期回归（远程拉起 5 次；锁屏 5 次） | 鼠标 ≤ 200 ms、画面 ≤ 700 ms | | |
| 电脑端占用（放视频时） | 记录，和里程碑 2 并排 | | |
| 使用者观感 | 记录 | | |

## 3. 每项改动的前后对比

| 改动 | 改动前 | 改动后 | 留没留 |
|---|---|---|---|
| 截屏路径 cpu709 → vpp（每秒真实新画面；翻转→显示中位） | | | |
| 封装 裸码流 → FLV（翻转→编码输出中位） | | | |
| 编码参数 `-async_depth 1 -latency 1` | | | |
| 解释器切换间隔 5 ms → 1 ms（心跳往返 99%；钩子回调 99%） | | | |
| iPad 显示的取法（立即 / 排 1 帧 / 排 2 帧里选定的那种，对里程碑 2 末的 layer/2） | | | |
| （派了才填）控制读线程优先级；电脑端拉开发帧间隔 | | | |

## 4. 延迟分段，和没达标的项

| 段 | 改动前中位 ms | 现在中位 ms |
|---|---|---|
| 翻转 → 编码输出 | | |
| 编码输出 → iPad 收完 | | |
| 收完 → 解码完 | | |
| 解码完 → 显示（目标显示时刻） | | |

（全部达标就写「无」。有没达标的：差多少、落在哪段、还剩什么可做；涉及问题 5 时，摆给使用者的数字、他的原话和日期。）

## 5. 未核实事项的结论

- 设计第 14 节第 13 项（4:2:0 的画面直接当图层内容）：____
- 第 14 项（全屏不透明的 Metal 图层是否少一帧）：带内量不到真实上屏时刻；本里程碑只记 `metal` 建不建得起来、颜色、主线程每拍耗时 ____；先后留给里程碑 5 相机复核。
- dts 警告的原因：____
- 心跳往返变慢的原因：____

## 6. 使用者的反馈和决定

## 7. 新发现，转入后续里程碑
```

Run: `grep -n "__" docs/notes/step2-m3-acceptance.md`
Expected: 没有输出（都填了）。
Run: `git add docs/notes/step2-m3-acceptance.md`
Run: `git commit -m "M3 acceptance: latency and pacing" -m "Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>"`
Run: `git push origin m3-latency`
合并到 `main` 不在本计划里：把验收结论告诉使用者，由他定。

---

## 读规格时定下的几处（规格没写死，本计划这样定）

| 规格里的说法 | 本计划的定法 | 理由 |
|---|---|---|
| 12 节「编码器直接吃 BGRA」 | 不重做；换成 ddagrab → `vpp_amf` → `h264_amf` 的显卡内路径 | BGRA 直接进编码器里程碑 2 已做（`bgra`），放视频时掉帧；主控实测 `vpp_amf` 放视频时仍是 60 张 |
| 6.2「去掉 `format=nv12`」之外没提帧同步 | `vpp` 路径固定带 `-fps_mode passthrough`；旧路径不带 | 实测现在的 60 帧有一半是 ffmpeg 补的重复帧；旧路径本来就出不满 60 张，去掉补帧 iPad 反而收不到 60 帧，所以只有出得满的路径才关 |
| 6.2 没提换封装会影响补帧 | 路径没指定帧同步方式、封装是 FLV 时，命令里显式写 `-fps_mode cfr` | ffmpeg 对 FLV 默认不补帧，不写的话旧路径一换封装帧数掉一半 |
| 8.2「每种用 4.1 甲和 4.2 跑 10 分钟」三条路径都比延迟 | 完整比的只有立即 / 排 1 帧 / 排 2 帧；另三条路径各跑一轮短的验可用性 | 按节拍显示时各路径回报的是同一个目标时刻，带内分不出先后；真实上屏差留给里程碑 5 相机 |
| 6.2「FLV…参数集单独一个包，电脑转成画面配置消息」 | 拆帧器把参数集拼回第一帧前面，交出 Annex-B；下游一行不改 | 留存码流、回放文件、`split_frame` 都按「第一帧带参数集的 Annex-B」写的；转一道的开销是每帧一次内存拷贝 |
| 6.2「不行的退路：管道空闲 2 ms 就当这帧收完」 | 不做 | 写计划时已用软件编码验过 FLV 逐帧写出；`h264_amf` 下不成立就停下汇报，不上这个不可靠的办法 |
| 8.2「三个候选和两种缓冲取法做成可切换（握手里的选项）」 | 握手里两个可选字段 `display`、`queue`；另保留 `immediate`（里程碑 1 的做法）当对照 | 主控要求在新截屏路径下把「立即显示」也重新比 |
| 8.2 候选一「槽里有新帧就取…没有新帧就不画」、缓冲「零缓冲 / 留一帧」 | 五种显示路径共用现有的 `FramePacer`：`queue = 1` 就是只留最新，`queue = 2` 就是多垫一帧（连同里程碑 2 的「长期深排就裁一帧」） | 排队逻辑和上屏方式无关，分开才能两两组合着比 |
| 8.2「再用慢动作相机复核最好的两种」 | 本里程碑不用相机；前两名各加跑一轮 10 分钟 | 规格 4.1 乙把相机排在里程碑 5；使用者没时间 |
| 4.1 甲「提交显示的时刻…改成按刷新节拍显示后，用 CADisplayLink 给的目标显示时刻」 | 所有显示方式都报目标显示时刻；立即显示的用最近一次刷新回调推算下一个刷新时刻 | 同一把尺子才能比。系统视频图层内部会不会再晚一帧，带内看不到，里程碑 5 相机复核 |
| 4.2「真正送显的帧数、被新帧顶掉的帧数」 | 沿用里程碑 2 的 `late_drop`、`queue_max`、`queue_avg`，不另加 `presented` / `replaced` | 意思相同，换名字要动两端和汇总 |
| 12 节「钩子回调延迟」 | 不改钩子；只量 `--switch-ms` 对它的影响，验收时复核 | 已达标（99% 536 µs） |
| 13 节问题 5 | 只在验收没达标且差距落在「翻转→编码输出」时，摆数据请使用者定 | 规格建议第一档全程不动；提前与否是使用者的决定 |

## 不在本里程碑（已有去处）

- 编码器进主程序、按需出关键帧、备用编码器：里程碑 6（问题 5）。本里程碑只在任务 18 第 6 步给出要不要提前的数据。
- 相机实拍延迟、和 Splashtop 对照：里程碑 5。
- 光标形状；光标带内延迟的目标（中位 ≤ 12 ms）：里程碑 4。本里程碑只保证不让它变差（`tick_ms_max`、`--switch-ms` 都看了钩子和主线程）。
- 混合无损、Metal 路径里合成图块：里程碑 6、7。本里程碑的 `MetalPresenter` 只画视频。
- `-intra_refresh_mb`、`-max_au_size`、码控换档：规格 6.3、6.4，里程碑 2 已筛过，本里程碑不重开。
- `DEFAULT_MODE` 仍是 `"smooth"`（里程碑 2 任务 15 漏改）：日常启动命令一直带 `--mode native`，不影响使用；要改得连同 `supervise` 里另一处默认值和几个测试一起动，留给下一次动 `__main__.py` 默认值的任务，这里只记一笔。
- `ddagrab` 的取帧时刻和桌面刷新不同步（轮询式截屏固有，规格 3.3 第一行）：命令行上没有办法，问题 5 的范围。
- 里程碑 1、2 台账里其余的遗留，和延迟、节奏无关的原样留着：回放追帧没有上限、`fidelity` 的几处边角、握手里非有限数、`StreamTap` 的边角、运行中显示器布局变化后重新找屏、两个电脑端实例互相顶、监听在所有地址上。

## 自查记录

**规格覆盖：** 见开头「范围对照」，内容 9 条、验收 5 条都有任务。主控交代的七项按原顺序对应：① 任务 2.0、2、2.1、9、10；② 任务 3、9、10；③ 任务 2.0、15；④ 任务 12；⑤ 任务 5～8、13、14；⑥ 任务 12、18；⑦ 任务 18。另外覆盖设计第 14 节第 13、14 项（任务 13 第 3 步、验收记录第 5 节）、第 15 节风险「FLV 输出不是逐帧立即写出」（任务 9 第 2 步）和「Metal 路径并不比现有图层好」（可切换；带内比不出来，任务 13 第 3 步只验可用性，先后留给里程碑 5）。

**占位符检查：** 实施者任务 2～8、14、15 里没有「待定」。任务 16 的表里「定成什么」一列由主控在派发前填，每格写了依据来自哪个任务的哪一步。实验记录和验收记录模板里的 `__` 是填写位置，任务 18 第 7 步用 `grep` 确认填完。

**代码验证：**
- 任务 2、3、4、5、15 的 Python 补丁：写完计划后从本文件里把代码块原样抽出来，按任务顺序应用到仓库现状（提交 69310e5 的 `pc/`、`shared/`，内容同 main 7574ff1）上。每个任务先只放测试和样例（红），再放实现（绿）。红的时候依次是 `failures=2, errors=4`、`failures=5, errors=7`、`errors=6`、`failures=1, errors=4`、`errors=5`；绿的时候 WSL（Python 3.12）依次是 397、417、425、430、435 个全过（各跳过 10 个）。审查前的版本在 Windows（Python 3.14）上跑过任务 5 之后和任务 15 之后两个状态（当时是 429、434 个，全过，没有跳过）；审查后加的一个用例（FLV 下显式固定帧率）只在 WSL 上重放过，Windows 没有重跑（主控正在上机测量，不去抢 CPU），由任务 3 的实施者第一次在 Windows 上跑。
- `flv.py` 另用本机 ffmpeg 9.1 的 libx264 软件编码小样对过真实的 FLV 输出（帧数、片 NAL 逐字节、色彩标记、到达时刻，见「已核实的事实」）。`h264_amf` 的 FLV 输出没有跑，任务 9 第一次真跑。
- 任务 16 的「16 个变红的用例」是把两个常量实际改掉后跑出来的名单，不是估的。
- 任务 6、7、8、14 的 Swift 代码没有在本机编译过，验证是 CI；补丁是对仓库现状的真实差异（不是手写的）。任务 6 测试里色彩的码值和期望用 Python 按同一组公式验算过。标了〔未核实〕的：`CMTimebaseCreateWithMasterClock` 的 Swift 参数标签、主机时钟和 `CACurrentMediaTime` 同一时基、IOSurface 直接当图层内容、运行时编译着色器。
- 主控工具 `ab.py` 的汇总部分用假日志试过（窗口截取、每秒帧数、延迟行的解析）；起进程和放视频的部分、`vppcolor.py`、`flvcheck.py` 只做了语法检查，第一次用时先看输出是否合理。
- 没有实测过、由上机步骤回答的假设：`vpp_amf` 转出来的矩阵和范围（任务 2.1；带显式色彩选项能跑已由主控实测）；dts 警告在两种真实封装下的表现（任务 9 第 1 步）；`hwupload` 后接 `vpp_amf` 能不能用（任务 2.1 第 1 步，备了实截的办法）；`h264_amf` 出 FLV 是否逐帧写出、`h264_metadata` 是否进了 FLV 的参数集、`-fps_mode cfr` 在 FLV 下是否把帧数补回 60（任务 9、任务 10 的 `c7-flv` 一轮）；三种取法在新截屏路径下的延迟和节奏、Metal 等路径建不建得起来（任务 13）；心跳变慢的原因（任务 13 第 6 步）。

**名字和类型一致性（跨任务核对过的）：**
- `Capture(tail, color, tag, pre, fps_mode)`（任务 2）↔ `offline.encode_cmd` 用 `pre`（任务 2）↔ 任务 2.1 的临时脚本用 `_replace(tail=…)`。
- `video.CONTAINERS` / `CONTAINER` / `ffmpeg_cmd(container=)`（任务 3）↔ `--container`（任务 3）↔ `flvcheck.py`（任务 9）↔ 任务 16。`video.sync_args(capture, container)`（任务 2 定义、任务 3 加第二个参数）只在 `ffmpeg_cmd` 里用。
- 显示方式的五个名字：`protocol.DISPLAYS`（任务 5）↔ `DisplayKind` 的原始值（任务 6，有测试断言顺序和拼写）↔ `--display` 的可选值（任务 5）↔ 任务 13 的矩阵。`queue` 的取值 `(1, 2)` 同理。
- 握手字段 `display`、`queue`：`hello_extra`（任务 5）↔ 样例 `hello_display`（任务 5）↔ `DisplayOptions(hello:)`（任务 6，测试直接解这条样例）。
- 统计键 `display`、`pong_us_max`、`tick_ms_max`、`present_lead_ms`：`PacingStats.take()` / `sendStats`（任务 6、7）↔ `measure.summarize_log`（任务 4）↔ `ab.py` 的 `KEYS`（任务 1）。`display_error`（任务 8）只进日志，汇总不读，任务 13 第 3 步直接看 `iPad {…}` 行。
- `rtt_up_ms`、`rtt_down_ms`：`control._dispatch`（任务 4）↔ `summarize_log`（任务 4）↔ 任务 13 第 6 步的判定表。
- `ServerDelegate.serverControlUp(_ peer:)`：`Server.swift` 和 `App.swift` 在任务 7 的同一个提交里一起改。
- 样例数 25：`test_protocol_v2.py`（任务 5）↔ `CoreTests.swift`（任务 6）。

## 任务之间共用的文件和接口（派发前先看）

| 文件 / 接口 | 谁产出 | 谁使用 | 注意 |
|---|---|---|---|
| `pc/usbscreen/video.py` | 2（`Capture` 加字段、`vpp`、`sync_args`），3（`CONTAINER`、`encode_args(container=)`、`VideoSource` 选拆帧器），15（`spaced`，条件），16（默认值） | 2.1、9～13 的全部上机步骤 | 2、3 之后默认命令和里程碑 2 逐项相同，16 才变。四个补丁按 2 → 3 →（15）→ 16 的顺序，每个以上一个之后的文件为底 |
| `pc/usbscreen/flv.py` | 3 | `video.VideoSource` | 交出的是 Annex-B；参数集只拼在它后面的第一帧上 |
| `pc/usbscreen/__main__.py` | 3（`--container`、日志行尾的封装），4（`SWITCH_MS`、`--switch-ms`），5（`--display`、`--queue`），15（`--min-gap-ms`，条件），16（`SWITCH_MS` 的值） | `ab.py` 透传这些参数 | 补丁必须按 3 → 4 → 5 →（15）的顺序，不能并行；参数名改了要同步任务 9～13 的命令和测量手册 |
| `pc/usbscreen/control.py` | 4（往返两程），5（`handshake(extra=)`） | `session.run_session` | 两个补丁动的是不同函数，顺序 4 → 5 |
| `pc/usbscreen/session.py` | 5（`hello_extra`），15（`min_gap_ms`，条件） | `supervise` | 15 把画面循环的 `for au in src.frames()` 换成 `video.spaced(…)`，别的不动 |
| `pc/usbscreen/measure.py` | 4（只加键） | `ab.py`、`summarize`、验收 | 已有的键和标签一个不改；`ab.py` 用 `s.get(键)`，任务 4 之前跑也不报错 |
| `pc/tests/test_main_supervise.py` | 3、4、5、（15）、16 都往里加或改 | — | 冲突最容易出在这里：每个任务的补丁以上一个任务之后的文件为底 |
| `shared/protocol-v2-vectors.json` | 5 | 5 的 Python 测试、6 的 Swift 测试 | 5 提交后不推送；6 推送时两边一起过 CI。条数 25 两边测试里都写死了 |
| 握手里的 `display`、`queue` | 电脑端 5；iPad 端 6（解析）、7（生效） | 13 才第一次真机对接 | 两端只靠样例和「协议改动速查」对齐；13 第 2、4 步每轮都先核统计里的 `display` |
| `ios/Core/Sources/USBScreenCore/DisplayOptions.swift` | 6；16 改 `standard` | 7（`DisplayOptions`、`Vsync`）、8（`YCbCr`） | 6 里因编译错误改了名字或签名，主控派 7、8 前同步进任务文本 |
| `ios/Sources/Presenters.swift` | 7（协议、系统视频图层），8（Metal、图层内容、失败原因） | `App.swift` | 8 的补丁以 7 之后的文件为底；8 还在 `App.swift` 的 `sendStats` 加一行、在 `VideoDecoder.swift` 加一个画面属性 |
| `ios/Sources/Server.swift` | 7（握手内容交给 App、应答耗时），14（优先级，条件） | `App.swift` | 7 改了 `ServerDelegate` 的方法签名，`App.swift` 必须同一个提交 |
| `t_present` 的含义 | 7 | 电脑端 `on_ack`、`LatencyProbe`（都不用改）；13 第 2 步核对新旧口径 | 装新包之前的数字是旧口径，之后是新口径；记录里每张表写明口径 |
| 对比工具 `.superpowers/m3/ab.py` | 1 | 9、10、12、13、18 | 不进仓库；标签别重名（结果按标签追加在同一个 tsv 里） |
| 各项结论（路径、封装、编码参数、切换间隔、显示方式） | 2.0、2.1、9、10、12、13（17） | 16（落地） | 16 派发前主控把值填进任务文本 |

顺序：【1】→【2.0】→ 2 →【2.1】→ 3 → 4 → 5 → 6 → 7 → 8；【9】→【10】→【12】在任务 5 之后就可以开始，和 6～8 并行（主控的上机实验不改仓库里的代码；实施者的 iPad 任务不碰 `pc/`，也不跑电脑端的全量测试）；→【13】（可以等使用者在场）→（14）→（15）→ 16 →【17】→【18】。编号到 18，另有 2.0、2.1 两个主控任务，原任务 11 并入了 2.0，实际 19 个；带【】的是主控（加使用者）任务，带（）的是条件任务。实施者任务逐个做（共用一个工作树）。任务 13 第 5 步落到「要问使用者」那一支时，顺序变成【17】在 16 之前。
