# ffmpeg ddagrab + h264_amf 探测结果

日期：2026-12-02。结论：**可行**。虚拟屏 1600x1200 可被 `ddagrab` 抓取，`h264_amf` 稳定编到 60 fps，但必须走软件下载转 NV12 的链路（见「最终命令」）。

## ffmpeg 来源与校验

- 版本：`ffmpeg version 9.1-essentials_build-www.gyan.dev`（gcc 16.2.0）
- 来源：gyan.dev release essentials（`tools/fetch_ffmpeg.sh` 下载，脚本校验官方 `.sha256` 通过）
- zip SHA256：`b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd`
- `bin\ffmpeg.exe` SHA256：`ed8f66cb877087a96f5bbb40a2944f0e764f2ad8870d5cb647360d912e62bc07`
- `bin/` 不进 git。
- 慢网络：直连（`--noproxy`）实测约 10~13 KB/s，脚本在直连低于 100 KB/s 持续 10 秒后自动改走代理，代理约 5 MB/s，整包 119 MB 约 30 秒。

## 可用性

- `h264_amf`、`hevc_amf`、`av1_amf`：均在编码器列表中。
- `ddagrab` 滤镜：存在。
- B 帧：日志提示 `The current GPU in use does not support H.264 B-frame encoding`，本机 GPU 不支持 B 帧，与 `-bf 0` 一致。

## 虚拟屏序号

- 本版本的 `ddagrab` **没有 `device_idx` 选项**（`Could not set non-existent option 'device_idx'`），只有 `output_idx`。计划里的 `device_idx` 参数必须去掉。
- 探测时系统里只有虚拟屏一个显示器（1600x1200 物理像素；系统缩放比例本次未测量，由 1600/1067 推算约为 150%），它就是 `output_idx=0`；`output_idx=1`、`2` 报 `Generic error in an external library`。
- 若以后接回 1920x1080 笔记本屏、`output_idx` 变化，需要重新按分辨率找一遍（1600x1200 的那个）。
- 抓 1 帧的日志行（原样，Task 4 的正则可依据它）：

```
  Stream #0:0: Video: wrapped_avframe, d3d11, 1600x1200 [SAR 1:1 DAR 4:3], 1 fps, 1 tbr, 1000k tbn
```

加了 `hwdownload,format=bgra,format=nv12` 之后输入行变为：

```
  Stream #0:0: Video: wrapped_avframe, nv12, 1600x1200 [SAR 1:1 DAR 4:3], 60 fps, 60 tbr, 1000k tbn, start 0.000001
```

## 编码链路踩坑

| 链路 | 结果 |
| --- | --- |
| 计划原命令：`ddagrab` 直出 d3d11 帧给 `h264_amf` | 失败：`SubmitInput() failed with error 18`，输出为空 |
| 输入图里加 `scale_d3d11=format=nv12` / `vpp_amf=format=nv12` | 失败：`Unknown error occurred` / `Invalid argument` |
| `ddagrab,hwdownload,format=bgra,format=nv12` 再给 `h264_amf` | 成功，60 fps |

## 30 秒测试（1600x1200，虚拟屏上有 ffplay 的 testsrc2 60fps 运动窗口）

命令见「最终命令」。共跑了两次，分别是两个 ffmpeg 版本，结束行如下（原样）：

- 9.0.1 full build（机器上另有的一份，仅作对照）：`frame= 1800 fps= 60 q=5.0 Lsize=   54602KiB time=00:00:29.98 bitrate=14918.1kbits/s dup=108 drop=0 speed=0.999x`
- 9.1 essentials（即 `bin\ffmpeg.exe`）：`frame= 1800 fps= 60 q=-0.0 Lsize=   54763KiB time=00:00:29.98 bitrate=14962.2kbits/s dup=36 drop=0 speed=   1x`
- `ffprobe -count_frames`：9.0.1 那次的 `probe.h264` 得到 `nb_read_frames=1800`（1600x1200，Main profile）；文件随后被 9.1 的那次覆盖。补测：用 `bin\ffprobe.exe` 数 9.1 那次的 `probe.h264`，同样 `nb_read_frames=1800`，1600x1200。Task 2 的切分器仍应再数一次作交叉验证。
- 码率约 14.9 Mbit/s，无报错。
- CPU：`ffmpeg` 进程约占 1 个逻辑核（采样 91.6% 与 103%，机器共 16 个逻辑核），整机合计 17%~21%（含其他在运行的程序与 ffplay）。
- `dup=36`：`ddagrab` 默认 `dup_frames=1`，屏幕没有新画面时复制上一帧维持 60 fps，所以静止画面也能稳定 60 fps。
- 软件编码对照（Step 6）：h264_amf 已达标，未测。

## 最终命令

注意：`output_idx=0` 是虚拟屏，只是因为探测时笔记本屏不在系统显示器列表里。程序里不能写死序号，必须按分辨率（1600x1200）找到虚拟屏。

```
bin\ffmpeg.exe -hide_banner -f lavfi -i ddagrab=output_idx=0:framerate=60:draw_mouse=0,hwdownload,format=bgra,format=nv12 -c:v h264_amf -usage ultralowlatency -rc cbr -b:v 15M -maxrate 20M -bf 0 -g 600 -bsf:v dump_extra -f h264 probe.h264
```

注意点：

- 去掉了 `device_idx`；`output_idx` 以实际找到的为准（当时是 0）。
- `ddagrab` 之后必须接 `hwdownload,format=bgra,format=nv12`。
- 帧数验证：Task 2 的切分器上线后再数一次 `probe.h264`。
