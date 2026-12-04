import unittest
from unittest import mock

from usbscreen import video


class FfmpegCmdTest(unittest.TestCase):
    def test_cmd_contains_capture_and_low_latency_encode(self):
        cmd = video.ffmpeg_cmd("ffmpeg.exe", 1)
        joined = " ".join(cmd)
        self.assertIn("ddagrab=output_idx=1:framerate=60:draw_mouse=0,"
                      "vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio", joined)
        self.assertNotIn("device_idx", joined)
        self.assertIn("-c:v h264_amf", joined)
        # 实机验收对比过 30M/2 秒关键帧：看不出更清楚，慢帧反而从 24 秒增到 71 秒，抖得更频繁，所以保持 15M/10 秒
        # （里程碑 1 的结论。里程碑 2 上机复测后改为 High 档 25M：翻转→提交显示中位从 113.6 ms 降到 89.4 ms，实验记录第 6 节）
        self.assertIn("-usage ultralowlatency -profile:v high -rc cbr -b:v 25M -maxrate 30M "
                      "-frame_skipping 0 -filler_data 0 -async_depth 1 -latency 1 -bf 0", joined)
        self.assertIn("-bf 0", joined)
        self.assertIn(f"-g {video.GOP}", joined)  # 第 2 步里程碑 1 起不发周期关键帧
        self.assertIn("-bsf:v h264_metadata=video_full_range_flag=0:colour_primaries=1:"
                      "transfer_characteristics=1:matrix_coefficients=1 ", joined)
        self.assertNotIn("dump_extra", joined)
        self.assertEqual(cmd[-3:], ["-f", "flv", "pipe:1"])

    def test_parse_resolution_from_ffmpeg_log(self):
        log = "  Stream #0:0: Video: wrapped_avframe, d3d11, 1600x1200 [SAR 1:1 DAR 4:3], 1 fps, 1 tbr, 1000k tbn"
        self.assertEqual(video.parse_resolution(log), (1600, 1200))
        self.assertIsNone(video.parse_resolution("Generic error in an external library"))


class ModeAndCaptureTest(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(tuple(video.MODES["smooth"]), ("smooth", 1600, 1200, 60, 150))
        self.assertEqual(tuple(video.MODES["native"]), ("native", 2048, 1536, 60, 200))   # 原生也是 60 帧（实验记录第 4 节）

    def test_defaults_are_the_m3_choice(self):
        self.assertEqual((video.CAPTURE, video.CONTAINER, video.path_color()), ("vpp", "flv", (1, 0)))
        self.assertEqual(video.ENC_ARGS, ["-usage", "ultralowlatency", "-profile:v", "high", "-rc", "cbr", "-b:v", "25M",
                                          "-maxrate", "30M", "-frame_skipping", "0", "-filler_data", "0",
                                          "-async_depth", "1", "-latency", "1"])
        self.assertEqual(video.ffmpeg_cmd("f", 1),
                         ["f", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
                          "-init_hw_device", "d3d11va=dx", "-filter_hw_device", "dx", "-f", "lavfi", "-i",
                          "ddagrab=output_idx=1:framerate=60:draw_mouse=0,"
                          "vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio",
                          "-fps_mode", "passthrough",
                          "-c:v", "h264_amf", "-usage", "ultralowlatency", "-profile:v", "high", "-rc", "cbr",
                          "-b:v", "25M", "-maxrate", "30M", "-frame_skipping", "0", "-filler_data", "0",
                          "-async_depth", "1", "-latency", "1",
                          "-bf", "0", "-g", str(video.GOP), "-bsf:v",
                          "h264_metadata=video_full_range_flag=0:colour_primaries=1:"
                          "transfer_characteristics=1:matrix_coefficients=1",
                          "-flush_packets", "1", "-flvflags", "no_duration_filesize", "-f", "flv", "pipe:1"])

    def test_module_defaults_are_read_at_call_time(self):
        # CAPTURE、ENC_ARGS 是调用时才读的：换掉它们，不带参数的命令、色彩、标记跟着一起变
        with mock.patch.object(video, "CAPTURE", "cpu"), mock.patch.object(video, "ENC_ARGS", ["-rc", "cqp"]):
            cmd = video.ffmpeg_cmd("f", 1, container="h264")
            self.assertEqual(cmd[cmd.index("-i") + 1],
                             "ddagrab=output_idx=1:framerate=60:draw_mouse=0,hwdownload,format=bgra,format=nv12")
            self.assertEqual(cmd[cmd.index("h264_amf") + 1:cmd.index("-bf")], ["-rc", "cqp"])
            self.assertEqual(cmd[cmd.index("-bsf:v") + 1], "dump_extra")
            self.assertEqual(video.path_color(), (0, 0))
            self.assertEqual(video.encode_args()[2:4], ["-rc", "cqp"])

    def test_paths_are_the_four_that_work_and_never_draw_the_mouse(self):
        self.assertEqual(sorted(video.CAPTURES), ["bgra", "cpu", "cpu709", "vpp"])
        for name in ("bgra", "cpu", "cpu709"):          # 下载到内存的三条：没有前置参数，用 ffmpeg 默认的帧同步
            with self.subTest(name):
                args = video.capture_args(name, 2, 30)
                self.assertEqual(args[:5], ["-fflags", "nobuffer", "-f", "lavfi", "-i"])
                self.assertTrue(args[5].startswith("ddagrab=output_idx=2:framerate=30:draw_mouse=0,hwdownload,format=bgra"))
                self.assertNotIn("device_idx", args[5])
                self.assertEqual((video.CAPTURES[name].pre, video.CAPTURES[name].fps_mode), ((), None))
                self.assertEqual(video.sync_args(name), [])
                self.assertNotIn("-fps_mode", video.ffmpeg_cmd("f", 2, capture=name, container="h264"))

    def test_vpp_path_stays_on_the_gpu_and_passes_frames_through(self):
        cmd = video.ffmpeg_cmd("f", 1, capture="vpp", container="h264")
        # 建设备的两个全局参数在输入之前；滤镜图里没有 hwdownload；截到几帧编几帧
        self.assertEqual(cmd[:13], ["f", "-hide_banner", "-loglevel", "error", "-fflags", "nobuffer",
                                    "-init_hw_device", "d3d11va=dx", "-filter_hw_device", "dx", "-f", "lavfi", "-i"])
        self.assertEqual(cmd[13], "ddagrab=output_idx=1:framerate=60:draw_mouse=0,"
                                  "vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio")
        self.assertEqual(cmd[14:17], ["-fps_mode", "passthrough", "-c:v"])
        self.assertNotIn("hwdownload", cmd[13])
        self.assertEqual(video.capture_args("vpp", 3, 30)[-1].split(",")[0], "ddagrab=output_idx=3:framerate=30:draw_mouse=0")
        self.assertEqual(video.sync_args("vpp"), ["-fps_mode", "passthrough"])
        self.assertEqual((video.path_color("vpp"), video.CAPTURES["vpp"].tag), ((1, 0), video.COLOR_TAG))
        self.assertEqual(cmd[-3:], ["-f", "h264", "pipe:1"])

    def test_capture_entries_written_with_three_fields_still_work(self):
        # 主控的临时脚本里有按三个字段写的 Capture(...)：前置参数和帧同步有默认值
        c = video.Capture("hwdownload,format=bgra", (0, 0), None)
        self.assertEqual((c.pre, c.fps_mode), ((), None))

    def test_colour_config_and_stream_tag_come_from_the_path_together(self):
        # 标了 BT.709 的路径，画面配置里也必须说 BT.709；没标的路径两头都是「未指定」
        for name, c in video.CAPTURES.items():
            with self.subTest(name):
                self.assertEqual(c.tag is not None, c.color == (1, 0))
                bsf = video.ffmpeg_cmd("f", 0, capture=name, container="h264")
                bsf = bsf[bsf.index("-bsf:v") + 1]
                self.assertEqual(bsf, (c.tag + "," if c.tag else "") + "dump_extra")
                self.assertEqual(video.path_color(name), c.color)
        self.assertEqual(video.CAPTURES["cpu"].tag, None)          # 实际是 BT.601，不标
        self.assertEqual(video.CAPTURES["cpu709"].color, (1, 0))
        # bgra：AMF 实际转成 BT.709 有限范围，却自标全范围；必须用完整标记覆盖（探测记录、实验记录 3.2）
        self.assertEqual(tuple(video.CAPTURES["bgra"]), ("hwdownload,format=bgra", (1, 0), video.COLOR_TAG, (), None))
        self.assertEqual(video.ffmpeg_cmd("f", 0, capture="cpu709", container="h264")[-6],
                         "h264_metadata=video_full_range_flag=0:colour_primaries=1:"
                         "transfer_characteristics=1:matrix_coefficients=1,dump_extra")
        self.assertEqual(video.COLOR_TAG_MATRIX, "h264_metadata=video_full_range_flag=0:matrix_coefficients=1")

    def test_bgra_path_hands_bgra_to_the_encoder(self):
        cmd = video.ffmpeg_cmd("f", 0, fps=30, capture="bgra", container="h264")
        self.assertEqual(cmd[cmd.index("-i") + 1], "ddagrab=output_idx=0:framerate=30:draw_mouse=0,hwdownload,format=bgra")
        self.assertEqual(cmd[cmd.index("-i") + 2], "-c:v")

    def test_enc_args_replace_rate_control_block_only(self):
        cmd = video.ffmpeg_cmd("f", 0, enc_args=["-rc", "qvbr", "-qvbr_quality_level", "22"], container="h264")
        i = cmd.index("h264_amf")
        self.assertEqual(cmd[i + 1:i + 7], ["-rc", "qvbr", "-qvbr_quality_level", "22", "-bf", "0"])
        self.assertNotIn("-usage", cmd)
        self.assertEqual(cmd[-3:], ["-f", "h264", "pipe:1"])

    def test_file_filter_mirrors_each_path_without_grabbing(self):
        self.assertEqual(video.file_filter("cpu"), "format=bgra,format=nv12")
        self.assertEqual(video.file_filter("cpu709"),
                         "format=bgra,scale=out_color_matrix=bt709:out_range=limited:threads=4,format=nv12")
        self.assertEqual(video.file_filter("bgra"), "format=bgra")
        # 显卡内的路径：文件输入先转成 BGRA 再上传成显卡帧，后面和截屏时一样
        self.assertEqual(video.file_filter("vpp"),
                         "format=bgra,hwupload,vpp_amf=format=nv12:color_profile=bt709:out_color_range=studio")

    def test_encode_args_end_with_the_container_and_no_output(self):
        self.assertEqual(video.encode_args()[-2:], ["-f", "h264"])
        with mock.patch.object(video, "ENC_ARGS", None):   # 没有默认参数表时退回按 bitrate_m 拼的那一组（里程碑 1 的写法）
            self.assertEqual(video.encode_args()[2:10], ["-usage", "ultralowlatency", "-rc", "cbr", "-b:v", "15M",
                                                         "-maxrate", "20M"])
            self.assertEqual(video.encode_args(bitrate_m=10)[6:10], ["-b:v", "10M", "-maxrate", "15M"])

    def test_flv_container_ends_the_command_differently_and_keeps_the_colour_tag(self):
        cmd = video.ffmpeg_cmd("f", 1, container="flv")
        self.assertEqual(cmd[-6:], ["-flush_packets", "1", "-flvflags", "no_duration_filesize", "-f", "flv", "pipe:1"][1:])
        # 参数集由 FLV 自己的参数集 tag 带：不再 dump_extra；色彩标记照打
        self.assertEqual(cmd[cmd.index("-bsf:v") + 1], video.COLOR_TAG)
        plain = video.ffmpeg_cmd("f", 1, capture="cpu", container="flv")     # 不打标记的路径：整个 -bsf:v 都不要
        self.assertNotIn("-bsf:v", plain)
        self.assertEqual(plain[plain.index("-g") + 2:], ["-flush_packets", "1", "-flvflags", "no_duration_filesize",
                                                         "-f", "flv", "pipe:1"])
        self.assertEqual(plain[plain.index("-c:v") - 2:plain.index("-c:v")], ["-fps_mode", "cfr"])
        self.assertEqual(video.encode_args(container="flv")[-2:], ["-f", "flv"])
        vpp = video.ffmpeg_cmd("f", 1, capture="vpp", container="flv")       # 路径自己定了帧同步方式的，照路径的来
        self.assertEqual((vpp[14:16], vpp[-3:]), (["-fps_mode", "passthrough"], ["-f", "flv", "pipe:1"]))
        self.assertEqual(vpp.count("-fps_mode"), 1)

    def test_flv_keeps_constant_frame_rate_for_paths_that_rely_on_duplicated_frames(self):
        # ffmpeg 对裸码流默认按固定帧率补帧，对 FLV 默认不补：路径没指定帧同步方式时，换成 FLV 要显式写 cfr，
        # 否则出不满 60 张的路径（cpu709 等）帧数会掉一半
        for name in ("cpu", "cpu709", "bgra"):
            with self.subTest(name):
                cmd = video.ffmpeg_cmd("f", 1, capture=name, container="flv")
                i = cmd.index("-fps_mode")
                self.assertEqual(cmd[i:i + 3], ["-fps_mode", "cfr", "-c:v"])
                self.assertLess(cmd.index("-i"), i)                           # 输出选项，在输入之后
                self.assertNotIn("-fps_mode", video.ffmpeg_cmd("f", 1, capture=name, container="h264"))
        self.assertEqual(video.sync_args("cpu709"), [])
        self.assertEqual(video.sync_args("cpu709", "flv"), ["-fps_mode", "cfr"])
        self.assertEqual(video.sync_args("vpp", "flv"), ["-fps_mode", "passthrough"])

    def test_container_default_is_read_at_call_time_and_checked(self):
        self.assertEqual((video.CONTAINERS, video.CONTAINER), (("h264", "flv"), "flv"))
        self.assertEqual(video.ffmpeg_cmd("f", 1)[-3:], ["-f", "flv", "pipe:1"])
        with mock.patch.object(video, "CONTAINER", "h264"):
            self.assertEqual(video.ffmpeg_cmd("f", 1)[-3:], ["-f", "h264", "pipe:1"])
            self.assertEqual(video.ffmpeg_cmd("f", 1, container="flv")[-3:], ["-f", "flv", "pipe:1"])
            self.assertEqual(video.encode_args()[-2:], ["-f", "h264"])       # 离线筛选不跟着变
        with self.assertRaises(ValueError):
            video.ffmpeg_cmd("f", 1, container="mkv")

    def test_unknown_capture_is_an_error(self):
        with self.assertRaises(KeyError):
            video.ffmpeg_cmd("f", 0, capture="nope")


if __name__ == "__main__":
    unittest.main()
