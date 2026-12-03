# M1 实机探测：`-g` 取值

- 日期：2026-12-03
- ffmpeg：9.1 essentials（`bin/ffmpeg.exe`），编码器 h264_amf

## 命令与结果

`-g 1000000`：

```
bin\ffmpeg.exe -hide_banner -loglevel error -y -f lavfi -i testsrc2=size=1600x1200:rate=60 -t 60 -pix_fmt nv12 -c:v h264_amf -usage ultralowlatency -rc cbr -b:v 15M -maxrate 20M -bf 0 -g 1000000 -bsf:v dump_extra -f h264 .superpowers\gop-probe.h264
```

返回码 0，无输出；计数：`3600 帧 1 个完整帧`。

`-g 216000`、`-g 36000`：第一个值已满足，未测。

结论：GOP = 1000000
