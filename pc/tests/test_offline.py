import os
import re
import tempfile
import types
import unittest

from unittest import mock

from usbscreen import __main__ as cli
from usbscreen import measure_ui, offline, quality, video

# 白名单核对过：与本机 bin\ffmpeg.exe（9.1）`-h encoder=h264_amf` 列出的选项一致（另含 -b:v 等通用选项）。
AMF_OPTIONS = {"-usage", "-profile:v", "-quality", "-rc", "-b:v", "-maxrate", "-enforce_hrd",
               "-filler_data", "-vbaq", "-frame_skipping", "-qvbr_quality_level", "-max_au_size", "-preanalysis",
               "-coder", "-latency", "-async_depth", "-bf", "-g"}


class CommandTest(unittest.TestCase):
    def test_every_candidate_is_a_flat_list_of_option_value_pairs(self):
        self.assertIn("base", offline.CANDIDATES)
        for name, args in offline.CANDIDATES.items():
            with self.subTest(name):
                self.assertEqual(len(args) % 2, 0)
                self.assertTrue(all(a.startswith("-") for a in args[0::2]), args)
                self.assertNotIn("-frame_skipping", args)       # 由 encode_cmd 统一加
                self.assertIn("-rc", args)
                self.assertTrue(set(args[0::2]) <= AMF_OPTIONS, set(args[0::2]) - AMF_OPTIONS)

    def test_default_encoder_args_are_the_screened_high_25m_candidate(self):
        # 实际截屏用的默认参数就是离线筛选、上机复测选出来的那一组（两处各写一份，video 不依赖 offline）
        base = offline.CANDIDATES["high_25m"] + offline._ALWAYS
        self.assertEqual(video.ENC_ARGS[:len(base)], base)
        self.assertEqual(video.ENC_ARGS[len(base):], ["-async_depth", "1", "-latency", "1"])   # 里程碑 3 加的两项，离线筛选不带

    def test_preanalysis_candidate_is_base_plus_an_explicit_switch(self):
        self.assertEqual(offline.CANDIDATES["base_preanalysis"], offline.CANDIDATES["base"] + ["-preanalysis", "1"])

    def test_encode_cmd_uses_the_capture_path_without_grabbing_the_screen(self):
        cmd = offline.encode_cmd("ff", ["-i", "ref.mkv"], "cpu709", offline.CANDIDATES["high"], "o.h264")
        self.assertNotIn("ddagrab", " ".join(cmd))
        self.assertEqual(cmd[cmd.index("-vf") + 1], "format=bgra,scale=out_color_matrix=bt709:out_range=limited:threads=4,format=nv12")
        i = cmd.index("-frame_skipping")
        self.assertEqual(cmd[i:i + 6], ["-frame_skipping", "0", "-filler_data", "0", "-bf", "0"])
        self.assertEqual(cmd[cmd.index("-bsf:v") + 1], video.COLOR_TAG + ",dump_extra")   # 标记跟着路径走
        plain = offline.encode_cmd("ff", ["-i", "ref.mkv"], "cpu", offline.CANDIDATES["base"], "o.h264")
        self.assertEqual(plain[plain.index("-bsf:v") + 1], "dump_extra")
        self.assertEqual(plain[plain.index("-vf") - 2:plain.index("-vf")], ["-i", "ref.mkv"])
        self.assertEqual(cmd[-3:], ["-f", "h264", "o.h264"])
        # 输出不按固定帧率补帧：参考片段有漏帧时，补出来的帧会让 PSNR 按序号对错位
        i = cmd.index("-fps_mode")
        self.assertEqual(cmd[i:i + 2], ["-fps_mode", "passthrough"])
        self.assertLess(cmd.index("ref.mkv"), i)                           # 是输出选项，在输入之后
        self.assertEqual(plain[plain.index("-fps_mode") + 1], "passthrough")

    def test_encode_cmd_creates_the_gpu_device_for_the_vpp_path(self):
        cmd = offline.encode_cmd("ff", ["-i", "ref.mkv"], "vpp", offline.CANDIDATES["base"], "o.h264")
        i = cmd.index("-init_hw_device")
        self.assertEqual(cmd[i:i + 4], ["-init_hw_device", "d3d11va=dx", "-filter_hw_device", "dx"])
        self.assertLess(i, cmd.index("-i"))                                # 全局选项，在输入之前
        self.assertTrue(cmd[cmd.index("-vf") + 1].startswith("format=bgra,hwupload,vpp_amf="))
        self.assertEqual(cmd.count("-fps_mode"), 1)                        # 帧同步只写一次（encode_args 里不带）
        self.assertNotIn("-init_hw_device", offline.encode_cmd("ff", ["-i", "r"], "cpu709", offline.CANDIDATES["base"], "o"))

    def test_ref_frames_cmd_counts_packets(self):
        self.assertEqual(offline.ref_frames_cmd("fp", "ref.mkv"),
                         ["fp", "-v", "error", "-select_streams", "v:0", "-count_packets",
                          "-show_entries", "stream=nb_read_packets", "-of", "csv=p=0", "ref.mkv"])

    def test_framemd5_cmd_and_parse(self):
        self.assertEqual(offline.framemd5_cmd("ff", "ref.mkv"),
                         ["ff", "-hide_banner", "-loglevel", "error", "-i", "ref.mkv", "-map", "0:v:0", "-f", "framemd5", "-"])
        text = ("#format: frame checksums\n#stream#, dts, pts, duration, size, hash\n"
                "0,          0,          0,        1, 12582912, aaaa\n0,          1,          1,        1, 12582912, bbbb\n\n")
        self.assertEqual(offline.parse_framemd5(text), ["aaaa", "bbbb"])

    def test_segments_keep_a_guard_band_inside_each_part_of_the_clip(self):
        self.assertEqual(offline.SEGMENTS, [("滚动", 0.5, 3.5), ("静止", 5.5, 9.5), ("拖窗口", 10.5, 14.5), ("视频", 17, 20)])

    def test_psnr_cmd_converts_reference_with_the_stream_matrix(self):
        cmd = offline.psnr_cmd("ff", "a.h264", "ref.mkv", 30, "bt601", True, "a.log")
        graph = cmd[cmd.index("-lavfi") + 1]
        self.assertIn("[1:v]settb=1/30,setpts=N,scale=out_color_matrix=bt601:out_range=full,format=yuv420p[ref]", graph)
        self.assertTrue(graph.startswith("[0:v]settb=1/30,setpts=N,setparams=colorspace=bt470bg:range=pc[enc];"), graph)
        self.assertTrue(graph.endswith("[enc][ref]psnr=stats_file=a.log"))
        self.assertIn("setparams=colorspace=bt709:range=tv[enc]",
                      offline.psnr_cmd("ff", "a.h264", "ref.mkv", 30, "bt709", False, "a.log")[-4])
        self.assertLess(cmd.index("-r"), cmd.index("-i"))                  # -r 是第一个输入的选项
        self.assertEqual(cmd[cmd.index("-r") + 1], "30")
        self.assertLess(cmd.index("a.h264"), cmd.index("ref.mkv"))

    def test_last_frame_cmd_escapes_the_comma(self):
        cmd = offline.last_frame_cmd("ff", "a.h264", 59, "a.yuv")
        self.assertEqual(cmd[cmd.index("-vf") + 1], "select=gte(n\\,59)")

    def test_sizes_cmd(self):
        self.assertEqual(offline.sizes_cmd("fp", "a.h264"), ["fp", "-v", "error", "-select_streams", "v:0",
                         "-show_entries", "packet=size", "-of", "csv=p=0", "a.h264"])

    def test_parse_sizes(self):
        self.assertEqual(offline.parse_sizes("10078\n2934,\n\nx\n 12 \n"), [10078, 2934, 12])


class StillStartTest(unittest.TestCase):
    """静止起点：滚动段之后，第一个「它后面连续 0.25 秒的帧都和它一模一样」的参考帧。"""

    @staticmethod
    def hashes(n, same_from, extra_dups=()):
        out = [f"h{i}" if i < same_from else "still" for i in range(n)]
        for i in extra_dups:
            out[i] = out[i - 1]
        return out

    def test_finds_the_first_frame_of_the_still_picture(self):
        self.assertEqual(offline.still_start(self.hashes(600, 297), 60), 297)     # 不是整 5 秒（300）也找得到
        self.assertEqual(offline.still_start(self.hashes(40, 10), 2), 10)

    def test_duplicates_inside_the_scroll_part_are_ignored(self):
        # 3.5 秒之前的重复帧（截屏补帧、滚动中的停顿）不看
        self.assertEqual(offline.still_start(self.hashes(600, 300, extra_dups=(50, 51, 52, 100)), 60), 300)

    def test_a_short_repeat_is_not_the_still_part(self):
        # 3.5 秒之后只重复了两三帧（不到 0.25 秒）：还在动，不算
        self.assertEqual(offline.still_start(self.hashes(600, 300, extra_dups=(230, 231, 250)), 60), 300)

    def test_none_when_the_picture_never_stops(self):
        self.assertIsNone(offline.still_start(self.hashes(600, 600), 60))
        self.assertIsNone(offline.still_start([], 60))


class ChartTest(unittest.TestCase):
    W, H = 320, 240

    def test_perfect_decode_gives_full_contrast_and_capped_psnr(self):
        _, _, bgra = quality.ppm_to_bgra(measure_ui.chart_ppm(self.W, self.H))
        y = quality.luma_plane(bgra, "bt709", False)
        self.assertEqual(offline.chart_metrics(y, self.W, self.H, "bt709", False),
                         {"hlines": 1.0, "vlines": 1.0, "checker": 1.0, "psnr": 100.0})

    def test_blurred_decode_gives_low_contrast(self):
        m = offline.chart_metrics(bytes([126]) * (self.W * self.H), self.W, self.H, "bt709", False)
        self.assertEqual((m["hlines"], m["vlines"], m["checker"]), (0.0, 0.0, 0.0))
        self.assertLess(m["psnr"], 15)


class ScreenTest(unittest.TestCase):
    def test_screen_runs_each_candidate_and_survives_an_encode_failure(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out, fps, w, h = tmp.name, 2, 32, 32
        seen = []

        def fake_run(cmd, **kw):
            seen.append(cmd)
            joined = " ".join(cmd)
            if "-count_packets" in cmd:
                return types.SimpleNamespace(returncode=0, stdout="40\n", stderr="")
            if "framemd5" in cmd:                               # 第 10 帧起画面不再变（正好第 5 秒）
                return types.SimpleNamespace(returncode=0, stderr="", stdout="#hash\n" + "".join(
                    f"0, {i}, {i}, 1, 3072, {'still' if i >= 10 else i}\n" for i in range(40)))
            if "ffprobe" in cmd[0]:
                return types.SimpleNamespace(returncode=0, stdout="\n".join(["5000"] * 10 + ["100"] * 30), stderr="")
            if "psnr=stats_file=" in joined:
                name = joined.rsplit("stats_file=", 1)[1].split()[0]
                with open(os.path.join(kw["cwd"], name), "w", encoding="utf-8") as f:
                    # 第 12 帧起达标；视频段（第 30 帧起）又跌回 40 以下：只看静止段，不能被它拖成「没稳住」
                    f.write("".join(f"n:{i} psnr_y:{30 if i < 12 or i >= 30 else 45}.00\n" for i in range(40)))
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")
            if "hqcbr" in cmd and any(c.endswith("ref.mkv") for c in cmd):
                return types.SimpleNamespace(returncode=1, stdout="", stderr="Invalid argument")
            if cmd[-1].endswith(".chart.yuv"):
                _, _, bgra = quality.ppm_to_bgra(measure_ui.chart_ppm(w, h))
                with open(cmd[-1], "wb") as f:
                    f.write(quality.luma_plane(bgra, "bt709", False) + bytes(w * h // 2))
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        lines = []
        res = offline.screen("ffmpeg", "ffprobe", "ref.mkv", out, fps, (w, h), "cpu709", "bt709", False,
                             names=["base", "hqcbr"], run=fake_run, log=lines.append)
        self.assertEqual(list(res), ["base"])
        r = res["base"]
        self.assertEqual(r["settle"], 2)                       # 第 5 秒（第 10 帧）停下，第 12 帧起 ≥ 40 dB（静止段内）
        self.assertIn(f"gte(n\\,{offline.CHART_SECONDS * fps - 1})", " ".join(sum(
            [c for c in seen if c[-1].endswith(".chart.yuv")], [])))
        self.assertEqual(r["segments"]["滚动"]["psnr_mean"], 30.0)
        self.assertEqual(r["segments"]["静止"]["psnr_min"], 30.0)
        self.assertEqual(r["segments"]["视频"]["bytes_max"], 100)
        self.assertEqual((r["bytes_max_kb"], r["frames"]), (4.9, 40))
        self.assertEqual(r["chart"]["vlines"], 1.0)
        self.assertEqual(lines[0], offline.HEADER + "（静止起点：参考片段第 10 帧，5.00 秒）")
        self.assertEqual(sum("-count_packets" in c for c in seen), 1)        # 参考片段的帧数只数一次（两个候选）
        self.assertEqual(sum("framemd5" in c for c in seen), 1)
        charts = [c for c in seen if c[-1].endswith(".chart.h264")]
        self.assertTrue(charts and all(c[c.index("-fps_mode") + 1] == "passthrough" for c in charts))
        self.assertTrue(lines[1].startswith("base | "))
        self.assertIn("编码失败：Invalid argument", lines[2])
        self.assertTrue(os.path.exists(os.path.join(out, "chart.ppm")))
        self.assertFalse(os.path.exists(os.path.join(out, "base.chart.yuv")))
        self.assertEqual(lines[1].count("|"), offline.HEADER.count("|"))

    def test_relative_paths_are_made_absolute_before_any_command_runs(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(tmp.name)
        seen = []

        def fake_run(cmd, **kw):
            seen.append((cmd, kw.get("cwd")))
            if "-count_packets" in cmd:
                return types.SimpleNamespace(returncode=0, stdout="40\n", stderr="")
            return types.SimpleNamespace(returncode=1, stdout="", stderr="nope")

        rel_ff = os.path.join("..", "bin", "ffmpeg.exe")
        offline.screen(rel_ff, "ffprobe", os.path.join("clips", "ref.mkv"), "out", 2, (32, 32), "cpu", "bt601", False,
                       names=["base"], run=fake_run, log=lambda line: None)
        self.assertEqual(seen[0][0][-1], os.path.join(os.getcwd(), "clips", "ref.mkv"))   # 数参考帧数那条也用绝对路径
        cmd = next(c for c, _ in seen if c[-1].endswith("base.h264"))
        self.assertTrue(os.path.isabs(cmd[0]), cmd[0])                       # 带目录的程序路径
        ref, out = cmd[cmd.index("-i") + 1], cmd[-1]
        self.assertEqual(ref, os.path.join(os.getcwd(), "clips", "ref.mkv"))
        self.assertEqual(out, os.path.join(os.getcwd(), "out", "base.h264"))
        self.assertTrue(os.path.isdir(os.path.join(tmp.name, "out")))
        self.assertEqual(offline._abs("ffprobe"), "ffprobe")               # 光一个名字的不动，留给 PATH

    def test_psnr_failure_is_reported_and_the_candidate_skipped(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        seen = []

        def fake_run(cmd, **kw):
            seen.append((cmd, kw.get("cwd")))
            bad = "psnr=stats_file=" in " ".join(cmd)
            return types.SimpleNamespace(returncode=1 if bad else 0, stdout="40\n" if "-count_packets" in cmd else "",
                                         stderr="No such file or directory" if bad else "")

        lines = []
        res = offline.screen("ffmpeg", "ffprobe", "ref.mkv", tmp.name, 2, (32, 32), "cpu", "bt601", False,
                             names=["base"], run=fake_run, log=lines.append)
        self.assertEqual(res, {})
        self.assertEqual(lines[1], "base | PSNR 对比失败：No such file or directory")
        psnr_cmd, cwd = next((c, d) for c, d in seen if "psnr=stats_file=" in " ".join(c))
        self.assertEqual(cwd, os.path.abspath(tmp.name))                     # 在输出目录里跑
        self.assertTrue(all(os.path.isabs(psnr_cmd[i + 1]) for i, c in enumerate(psnr_cmd) if c == "-i"), psnr_cmd)


class ScreenFailureTest(unittest.TestCase):
    def run_screen(self, fake):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lines = []
        res = offline.screen("ffmpeg", "ffprobe", "ref.mkv", tmp.name, 2, (32, 32), "cpu", "bt601", False,
                             names=["base", "high"], run=fake, log=lines.append)
        return res, lines

    def base_fake(self, chart=None, probe_rc=0, ref_frames="40\n", ref_rc=0, stream_frames=40, psnr_frames=40):
        self.cmds = []

        def fake(cmd, **kw):
            self.cmds.append(cmd)
            joined = " ".join(cmd)
            ok = types.SimpleNamespace(returncode=0, stdout="", stderr="")
            if "-count_packets" in cmd:
                return types.SimpleNamespace(returncode=ref_rc, stdout=ref_frames, stderr="ref.mkv: Invalid data")
            if "ffprobe" in cmd[0]:
                return types.SimpleNamespace(returncode=probe_rc, stdout="100\n" * stream_frames, stderr="no such stream")
            if "psnr=stats_file=" in joined:
                name = joined.rsplit("stats_file=", 1)[1].split()[0]
                with open(os.path.join(kw["cwd"], name), "w", encoding="utf-8") as f:
                    f.write("".join(f"n:{i} psnr_y:45.00\n" for i in range(psnr_frames)))
            elif chart and (cmd[-1].endswith(".chart.yuv") or cmd[-1].endswith(".chart.h264")):
                return chart(cmd)
            return ok
        return fake

    def test_short_chart_frame_is_a_chart_failure_not_a_crash(self):
        def short(cmd):
            if cmd[-1].endswith(".chart.yuv"):
                with open(cmd[-1], "wb") as f:
                    f.write(b"\x00" * 10)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        res, lines = self.run_screen(self.base_fake(short))
        self.assertEqual(list(res), ["base", "high"])                       # 两个候选都跑完
        self.assertNotIn("chart", res["base"])
        self.assertTrue(any(l.startswith("base | 测试图失败：取帧结果长度不对：要 1024 字节，实际 10") for l in lines), lines)

    def test_chart_frame_failure_shows_the_stderr(self):
        def bad(cmd):
            if cmd[-1].endswith(".chart.yuv"):
                return types.SimpleNamespace(returncode=1, stdout="", stderr="Output file is empty")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        _, lines = self.run_screen(self.base_fake(bad))
        self.assertIn("base | 测试图失败：取帧失败：Output file is empty", lines)

    def test_frame_count_mismatch_skips_the_candidate_and_says_which_counts(self):
        # 参考片段漏帧（38 帧）而码流被补成 40 帧：按序号对 PSNR 就错位了，不出数
        for kw, want in ((dict(ref_frames="38\n"), "码流 40、PSNR 40、参考 38"),
                         (dict(stream_frames=40, psnr_frames=38), "码流 40、PSNR 38、参考 40"),
                         (dict(stream_frames=39, psnr_frames=39), "码流 39、PSNR 39、参考 40")):
            res, lines = self.run_screen(self.base_fake(**kw))
            self.assertEqual(res, {}, kw)
            self.assertEqual(lines[1:], [f"base | 帧数对不上：{want}", f"high | 帧数对不上：{want}"])
            self.assertEqual(sum("-count_packets" in c for c in self.cmds), 1)   # 参考帧数只数一次
            self.assertFalse(any(c[-1].endswith(".chart.h264") for c in self.cmds))  # 跳过的候选不再编测试图

    def test_reference_frame_count_that_cannot_be_read_stops_the_screening(self):
        for kw in (dict(ref_rc=1), dict(ref_frames="N/A\n")):
            res, lines = self.run_screen(self.base_fake(**kw))
            self.assertEqual(res, {})
            self.assertEqual(len(lines), 1, lines)
            self.assertTrue(lines[0].startswith("数不出参考片段的帧数"), lines)
            self.assertEqual(len(self.cmds), 1)                               # 一个候选都没编

    def test_header_says_so_when_the_still_start_was_not_found(self):
        res, lines = self.run_screen(self.base_fake())                        # 假的 framemd5 没有输出
        self.assertEqual(lines[0], offline.HEADER + "（没找到静止起点，按第 5 秒算）")
        self.assertEqual(res["base"]["settle"], 0)                            # 第 10 帧（5 秒 × 2 帧）起就是 45 dB

    def test_ffprobe_failure_is_reported_with_its_reason(self):
        res, lines = self.run_screen(self.base_fake(probe_rc=1))
        self.assertEqual(res, {})
        self.assertIn("base | ffprobe 读帧大小失败：no such stream", lines)


class ProbePathsTest(unittest.TestCase):
    W, H, FPS = 64, 64, 2

    def yuv(self, matrix, full):
        """测试图按给定矩阵转成的 yuv420p 一帧（色度按色条填）。"""
        _, _, bgra = quality.ppm_to_bgra(measure_ui.chart_ppm(self.W, self.H))
        y = quality.luma_plane(bgra, matrix, full)
        bar_w, cw = self.W // 8, self.W // 2
        row_u = bytes(quality.ycbcr(*measure_ui.BARS[min(7, 2 * x // bar_w)], matrix, full)[1] for x in range(cw))
        row_v = bytes(quality.ycbcr(*measure_ui.BARS[min(7, 2 * x // bar_w)], matrix, full)[2] for x in range(cw))
        return y + row_u * (self.H // 2) + row_v * (self.H // 2)

    def test_bar_samples_read_the_right_pixels(self):
        got = offline.bar_samples(self.yuv("bt709", False), self.W, self.H)
        self.assertEqual(got, [quality.ycbcr(*rgb, "bt709", False) for rgb in measure_ui.BARS])

    def test_reports_matrix_cpu_and_failures_per_path(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cmds = []

        def fake_run(cmd, **kw):
            cmds.append(cmd)
            joined = " ".join(cmd)
            if cmd[cmd.index("-vf") + 1] == "format=bgra" and "chart.ppm" in joined:
                return types.SimpleNamespace(returncode=1, stdout="", stderr="SubmitInput() failed with error 18")
            if cmd[-1].endswith(".yuv"):
                matrix = "bt709" if "out_color_matrix=bt709" in " ".join(cmds[-2]) else "bt601"
                with open(cmd[-1], "wb") as f:
                    f.write(self.yuv(matrix, False))
            err = "bench: utime=1.500s stime=0.500s rtime=4.000s" if "-benchmark" in cmd else ""
            return types.SimpleNamespace(returncode=0, stdout="", stderr=err)

        lines = []
        res = offline.probe_paths("ffmpeg", tmp.name, self.FPS, (self.W, self.H),
                                  names=["cpu", "cpu709", "bgra"], run=fake_run, log=lines.append)
        self.assertIsNone(res["bgra"])
        self.assertEqual((res["cpu"]["matrix"], res["cpu"]["full"], res["cpu"]["bars_err"]), ("bt601", False, 0))
        self.assertEqual(res["cpu709"]["matrix"], "bt709")
        self.assertEqual(res["cpu"]["cpu_ms"], 100.0)                 # 2 秒 CPU / (10 秒 × 2 帧)
        self.assertEqual(res["cpu"]["chart"]["vlines"], 1.0)
        self.assertEqual(lines[1], "cpu | 能用 | bt601 有限范围（0，次优 20） | 1.0/1.0/1.0 | 100.0")
        self.assertEqual(lines[3], "bgra | 不能用：编码失败：SubmitInput() failed with error 18")
        tagged = next(c for c in cmds if "path-cpu709.h264" in c[-1])
        self.assertEqual(tagged[tagged.index("-bsf:v") + 1], video.COLOR_TAG + ",dump_extra")  # 留下的文件带标记，可用 ffprobe 核
        bench = next(c for c in cmds if "-benchmark" in c)
        self.assertEqual(bench[1:5], ["-benchmark", "-hide_banner", "-loglevel", "info"])
        self.assertIn("testsrc2=size=64x64:rate=2", bench)
        self.assertFalse(any("ddagrab" in " ".join(c) for c in cmds))  # 不截屏
        self.assertEqual(res["cpu"]["second_err"], 20)
        self.assertFalse(res["cpu"]["unsure"])
        cmds.clear()
        offline.probe_paths("ffmpeg", tmp.name, self.FPS, (self.W, self.H), names=["cpu"],
                            enc_args=["-rc", "cqp", "-colorspace", "bt709"], run=fake_run, log=lines.append)
        self.assertIn("-colorspace", cmds[0])
        self.assertNotIn("-usage", cmds[0])


    def probe(self, fake, **kw):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lines = []
        res = offline.probe_paths("ffmpeg", tmp.name, self.FPS, (self.W, self.H), names=["cpu"], run=fake,
                                  log=lines.append, **kw)
        return res, lines

    def test_short_yuv_is_a_failed_path_with_the_extract_stderr(self):
        def fake(cmd, **kw):
            if cmd[-1].endswith(".yuv"):
                with open(cmd[-1], "wb") as f:
                    f.write(b"\x00" * 5)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        res, lines = self.probe(fake)
        self.assertIsNone(res["cpu"])
        self.assertIn("cpu | 不能用：取帧结果长度不对：要 6144 字节，实际 5", lines[1])

    def test_extract_failure_shows_the_extract_stderr_not_the_encode_one(self):
        def fake(cmd, **kw):
            bad = cmd[-1].endswith(".yuv")
            return types.SimpleNamespace(returncode=1 if bad else 0, stdout="", stderr="no frame" if bad else "")
        _, lines = self.probe(fake)
        self.assertEqual(lines[1], "cpu | 不能用：取帧失败：no frame")

    def test_unsure_verdict_and_full_range_note(self):
        gray = bytes([128]) * (self.W * self.H * 3 // 2)       # 色条全是灰：谁也不像

        def fake(cmd, **kw):
            if "ffprobe" in cmd[0]:
                return types.SimpleNamespace(returncode=0, stdout="pc\n", stderr="")
            if cmd[-1].endswith(".yuv"):
                with open(cmd[-1], "wb") as f:
                    f.write(gray)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        res, lines = self.probe(fake, ffprobe="ffprobe")
        self.assertTrue(res["cpu"]["unsure"])
        self.assertEqual(res["cpu"]["color_range"], "pc")
        self.assertIn(" | 判不出（最优 ", lines[1])
        self.assertTrue(lines[1].endswith("色条判别不可信，以 iPad 回传为准"), lines[1])

    def test_ffprobe_failure_is_noted(self):
        def fake(cmd, **kw):
            if "ffprobe" in cmd[0]:
                return types.SimpleNamespace(returncode=1, stdout="", stderr="boom")
            if cmd[-1].endswith(".yuv"):
                with open(cmd[-1], "wb") as f:
                    f.write(self.yuv("bt601", False))
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        res, lines = self.probe(fake, ffprobe="ffprobe")
        self.assertIsNone(res["cpu"]["color_range"])
        self.assertIn("ffprobe 读 color_range 失败：boom", lines[1])

    def test_verdict_thresholds(self):
        self.assertEqual(offline._verdict([(0, "a", 0), (14, "b", 0)]), (0, 14, False))
        self.assertTrue(offline._verdict([(4, "a", 0), (30, "b", 0)])[2])      # 最优偏差 > 3
        self.assertTrue(offline._verdict([(1, "a", 0), (3, "b", 0)])[2])       # 相差 < 3
        self.assertFalse(offline._verdict([(3, "a", 0), (6, "b", 0)])[2])


class OfflineColorDefaultTest(unittest.TestCase):
    def test_defaults_follow_the_capture_path(self):
        self.assertEqual(cli.offline_color("cpu"), ("bt601", False))
        self.assertEqual(cli.offline_color("cpu709"), ("bt709", False))
        self.assertEqual(cli.offline_color("cpu709", "bt601", True), ("bt601", True))

    def test_main_prints_the_combination_and_passes_it_on(self):
        with mock.patch.object(cli, "reconfigure_output"), mock.patch.object(offline, "screen") as scr, \
                mock.patch("builtins.print") as pr:
            cli.main(["offline", "--ref", "r.mkv", "--capture", "cpu709"])
        self.assertEqual(scr.call_args.args[7:9], ("bt709", False))
        self.assertIn("bt709 有限范围算 PSNR（按该路径的色彩推）", pr.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
