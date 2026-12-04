# 里程碑 2 前的探测：截屏与颜色转换能不能挪到显卡上

- 日期：2026-12-03 18:30～18:45
- ffmpeg：9.1 essentials（`bin/ffmpeg.exe`），AMD Radeon 核显，h264_amf
- 测法：从虚拟屏（ddagrab `output_idx=1`，1600×1200）编码 6～8 秒，输出丢弃（`-f null -`，不存画面），`-benchmark` 记 CPU 时间。当时副屏内容比较静止，绝对值偏低，只看相对差别。主程序同时在跑（另占一个编码会话）。

## 本机 ffmpeg 有什么

- `h264_amf` 的输入格式：`nv12 yuv420p d3d11 dxva2_vld p010le amf bgr0 rgb0 bgra argb rgba x2bgr10le rgbaf16le`（`-h encoder=h264_amf`）。
- `h264_amf` 有 `-async_depth`（1～42，默认 16，说明原文：「Higher values increase output latency」）、`-preanalysis`、`-latency`、码控 `qvbr` `hqvbr` `hqcbr` `vbr_latency`、`-qvbr_quality_level`。
- 显卡滤镜：`scale_d3d11`、`scale_d3d12`、`vpp_amf`（AMF 缩放与格式转换）、`hwmap`、`hwupload`；截屏源：`ddagrab`、`vsrc_amf`（AMD AMF 截屏，选项 `monitor_index`、`framerate`、`duplicate_output`、`capture_mode`：`keep_framerate` / `wait_for_present` / `get_current`）。

## 结果

| 管线 | 结果 | CPU（user+sys / 实际时长） |
|---|---|---|
| 现状：`ddagrab,hwdownload,format=bgra,format=nv12` → h264_amf | 正常 | 5.08 s / 8.04 s ≈ 0.63 核 |
| `ddagrab,hwdownload,format=bgra` → h264_amf（BGRA 直接给编码器，转换在 AMF 内部做） | 正常 | 3.14 s / 8.02 s ≈ 0.39 核 |
| 同上加 `-async_depth 1` | 正常，59 帧/秒 | 2.28 s / 6.03 s ≈ 0.38 核 |
| `-init_hw_device d3d11va=dx -filter_hw_device dx` + `ddagrab`（d3d11 帧直接给 h264_amf） | 失败：`SubmitInput() failed with error 18` | — |
| 同上再加 `-init_hw_device amf=am@dx`；或 `-async_depth 1` / `4` | 同样失败（error 18） | — |
| `ddagrab,scale_d3d11=format=nv12` | 打开输入就失败（`Error opening input: Unknown error occurred`） | — |
| `vsrc_amf=monitor_index=1:framerate=60`（含 `capture_mode=wait_for_present`、`-async_depth 1/4`） | 截屏初始化成功（1600×1200），编码失败：`SubmitInput() failed with error 29` | — |

## 结论

- 能用的省 CPU 做法：去掉 `format=nv12`，把 BGRA 直接交给 h264_amf。本次静止画面下 CPU 降约四成；画面变化大时预计省得更多（M1 验收里间歇高占用来自 CPU 上的 BGRA→NV12），里程碑 2 上机时用同样的采样复测。
- 全程不出显存（d3d11 / amf 帧直接进编码器）在这个 ffmpeg 版本上不通，原因〔未核实〕（error 18、29 的含义未查）。留给里程碑 6「编码器进主程序」的原型再看。
- BGRA 交给 AMF 后，颜色矩阵（BT.601 / BT.709）和范围（full / limited）由 AMF 决定，写进码流的 VUI 和 iPad 端的解释是否一致〔未核实〕——里程碑 2 的「色彩矩阵与范围对齐」任务必须先核这一点（看码流 SPS 的 VUI；用纯色和灰阶条在 iPad 截图上比对数值）。
- `-async_depth 1` 可用；它对「截屏 → 编码输出」75 ms 的影响在里程碑 4 用带内测量量。

## 虚拟屏驱动

- 配置文件 `C:\VirtualDisplayDriver\vdd_settings.xml`（2026-12-02 装驱动时写的；只读查看，未改）：1 个虚拟屏；分辨率表里已有 `2048×1536@60`、`1600×1200@60`、`1024×768@60` 等；全局刷新率 60/90/120/144/165/244。
- 所以切到原生 2048×1536 不用改驱动，只在 Windows「显示设置」里把虚拟屏分辨率改成 2048×1536、缩放按问题 3 选（这是使用者步骤）。1280×960 不在表里，解码余量实验用测试源或回放文件，不必切虚拟屏。

## 不截屏的路径探测（任务 7，2026-12-03 晚）

测法：`python -m usbscreen offline --paths`（测试图循环 2 秒，三条路径各用 h264_amf 编码，取第 59 帧判色条；不截屏）。

2048×1536@30（`--out ..\.superpowers\m2\paths`）：

```
路径 | 能否用 | 色彩矩阵与范围（色条最大偏差，次优偏差） | 线对对比度 横/竖/棋盘 | 每帧 CPU ms
cpu | 能用 | bt601 有限范围（0，次优 20） | 1.0/1.0/1.0 | 86.62
cpu709 | 能用 | bt709 有限范围（0，次优 20） | 1.0/1.0/1.0 | 94.27
bgra | 能用 | bt709 有限范围（1，次优 20） | 1.0/1.0/1.0 | 50.11 | 色条判别不可信，以 iPad 回传为准
```

1600×1200@60（`--out ..\.superpowers\m2\paths60`）：

```
路径 | 能否用 | 色彩矩阵与范围（色条最大偏差，次优偏差） | 线对对比度 横/竖/棋盘 | 每帧 CPU ms
cpu | 能用 | bt601 有限范围（0，次优 20） | 1.0/1.0/1.0 | 53.75
cpu709 | 能用 | bt709 有限范围（0，次优 20） | 1.0/1.0/1.0 | 51.67
bgra | 能用 | bt709 有限范围（1，次优 20） | 1.0/1.0/1.0 | 28.12 | 色条判别不可信，以 iPad 回传为准
```

ffprobe（`stream=profile,level,pix_fmt,color_range,color_space,color_transfer,color_primaries`）：

```
path-cpu709（2048×1536）: Main, level=50, yuv420p, tv, bt709, bt709, bt709
path-bgra  （2048×1536）: Main, level=50, yuvj420p, pc, bt709, unknown, unknown
path-cpu   （2048×1536）: Main, level=50, yuv420p, tv, unknown, unknown, unknown
path-bgra  （1600×1200）: Main, level=42, pc, bt709
path-cpu   （1600×1200）: Main, level=42, tv, unknown
```

`bgra` 再跑一次，编码参数加 `-color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709`：结果不变（仍 `pc, bt709, unknown, unknown`），AMF 不理这四项。

**`bgra` 的真实数据（不做范围换算直接读）**：第 30 帧按 `yuvj420p` 原样导出，色条中心的 Y 依次为 `235 219 188 173 78 63 32 16`、灰阶 `43 71 98 126 153 181 208`，与 BT.709 有限范围的理论值逐个相同（理论表见任务 2 审查）。对照 `cpu709`（标 tv）同样导出时 ffmpeg 做了 tv→pc 换算，得 `255 236 200 183 72 55 19 0`。所以：**AMF 把 BGRA 转成了 BT.709 有限范围，却在 VUI 里标成全范围（pc），标错了。**

**重标验证**：`ffmpeg -i path-bgra.h264 -c copy -bsf:v h264_metadata=video_full_range_flag=0:colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1` 后，ffprobe 读到 `yuv420p, tv, bt709, bt709, bt709`；解码出的色条 Y 仍是 `235 … 16`。即 `video.COLOR_TAG` 能把 AMF 的错标覆盖掉。

结论：
- 带标记的 AMF 码流能不能出 = **能**（颜色关卡第一项通过）。
- `bgra` 的矩阵与范围 = **BT.709 有限范围**（AMF 自标为全范围，必须用 `COLOR_TAG` 覆盖）。
- 截屏路径 = **`bgra` + `COLOR_TAG`**（每帧 CPU 约为 `cpu709` 的一半）；任务 14 把 `CAPTURES["bgra"]` 设为 `color=(1, 0)`、`tag=COLOR_TAG`。iPad 实际按什么显示，以任务 13a 的回传与截图为准。
- 另记：2048×1536@30 的码流是 Main 档 5.0 级，超过 A7 公开规格的 4.2 级；iPad 能否解由任务 12 回放回答。
