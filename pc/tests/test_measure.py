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

    def test_hook_cb_us_and_hook_ms_resolution_aware_stats(self):
        lines = [
            '10:00:01 PC {"hook_ms": [0, 0, 16, 15, 4294967000], "hook_cb_us": [10, 20, 30, 40, 1000]}',
            '10:00:02 PC {"hook_ms": [0], "hook_cb_us": [50]}',
        ]
        s = measure.summarize_log(lines)
        self.assertEqual(s["hook_n"], 5)  # 4294967000 被丢弃
        self.assertEqual(s["hook_ms_max"], 16)
        self.assertEqual(s["hook_ms_mean"], 31 / 5)
        self.assertEqual(s["hook_ms_nonzero_pct"], 40.0)
        self.assertEqual((s["hook_cb_us_p50"], s["hook_cb_us_p99"], s["hook_cb_us_max"]), (30, 1000, 1000))
        self.assertEqual(s["hook_cb_n"], 6)

    def test_hook_stats_none_without_samples(self):
        s = measure.summarize_log([])
        self.assertIsNone(s["hook_ms_mean"])
        self.assertIsNone(s["hook_ms_nonzero_pct"])
        self.assertIsNone(s["hook_cb_us_p99"])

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

    def test_format_rounds_floats_to_two_decimals(self):
        s = {key: None for key, _ in measure.LABELS}
        s["hook_ms_mean"], s["fps_median"], s["bytes_max"] = 13.254999999999999, 60.0, 5000
        text = measure.format_summary(s)
        self.assertIn("事件到回调入口延迟 ms 平均（分辨率约 15.6 ms）: 13.25", text)
        self.assertNotIn("13.254999", text)
        self.assertIn("解码帧率中位: 60.0", text)
        self.assertIn("每帧字节 最大: 5000", text)
        self.assertIn("解码帧率最低: None", text)

    def test_format_keeps_small_hook_values(self):
        s = {key: None for key, _ in measure.LABELS}
        s["hook_ms_mean"], s["hook_ms_nonzero_pct"] = 0.0471234, 0.3
        text = measure.format_summary(s)
        self.assertIn("平均（分辨率约 15.6 ms）: 0.047", text)
        self.assertIn("hook_ms 非零样本占比 %: 0.3", text)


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
10:00:02.600 忽略重复的完整帧请求：世代 1 已在重启
10:00:09.000 会话结束：iPad 关闭了控制连接
"""


class SummarizeM1Test(unittest.TestCase):
    def test_millisecond_timestamps_and_m1_fields(self):
        s = measure.summarize_log(M1_LOG.splitlines())
        self.assertEqual(s["ipad_seconds"], 2)
        self.assertEqual((s["rtt_n"], s["rtt_ms_p50"], s["rtt_ms_p99"], s["rtt_ms_max"]), (3, 1.1, 4.0, 4.0))
        self.assertEqual((s["out2present_ms_p50"], s["out2present_ms_p95"], s["out2present_ms_p99"]), (20.0, 30.0, 30.0))
        self.assertEqual(s["unacked_max"], 7)
        self.assertEqual((s["realigns"], s["keyframe_requests"]), (1, 1))  # 「忽略重复的完整帧请求」那行不计
        self.assertEqual(s["one_frame_tick_ratio"], round(114 / 120, 4))
        self.assertEqual((s["ticks0"], s["ticks2p"], s["gap_max"], s["stall_seconds"]), (5, 1, 4, 1))
        self.assertEqual((s["inflight_max"], s["thermal_max"]), (3, 1))
        self.assertEqual((s["cursor_ms_p50_median"], s["cursor_ms_p95_median"]), (10.0, 16.0))
        self.assertEqual(len(s["events"]), 5)

    def test_display_queue_fields(self):
        lines = ["10:00:01.000 iPad {'ticks0': 0, 'ticks1': 60, 'ticks2p': 0, 'queue_max': 1, 'late_drop': 0}",
                 "10:00:02.000 iPad {'ticks0': 1, 'ticks1': 59, 'ticks2p': 0, 'queue_max': 2, 'late_drop': 3}",
                 "10:00:03.000 iPad {'ticks0': 0, 'ticks1': 60, 'ticks2p': 0, 'queue_max': 1, 'late_drop': 1}"]
        s = measure.summarize_log(lines)
        self.assertEqual((s["queue_max"], s["late_drop"]), (2, 4))
        self.assertEqual(s["one_frame_tick_ratio"], round(179 / 180, 4))
        text = measure.format_summary(s)
        self.assertIn("等待显示的帧数 最大: 2", text)
        self.assertIn("排队超深丢掉的帧数: 4", text)

    def test_queue_avg_is_median_of_seconds(self):
        lines = [f"10:00:0{i}.000 iPad {{'ticks1': 60, 'queue_max': 2, 'late_drop': 0, 'queue_avg': {v}}}"
                 for i, v in enumerate([1.02, 1.9, 1.05], 1)]
        s = measure.summarize_log(lines)
        self.assertEqual(s["queue_avg_median"], 1.05)
        self.assertIn("排队深度均值（各秒中位）: 1.05", measure.format_summary(s))

    def test_old_log_without_display_queue_fields_gives_none(self):
        s = measure.summarize_log(M1_LOG.splitlines())
        self.assertIsNone(s["queue_max"])
        self.assertIsNone(s["late_drop"])
        self.assertIsNone(s["queue_avg_median"])
        self.assertIn("排队超深丢掉的帧数: None", measure.format_summary(s))

    def test_m3_fields_rtt_legs_ipad_timings_display_and_stall_rate(self):
        lines = ['10:00:01.000 PC {"rtt_ms": [2.0, 9.0], "rtt_up_ms": [1.0, 1.5], "rtt_down_ms": [1.0, 7.5]}',
                 "10:00:01.100 iPad {'ticks1': 60, 'gap_max': 0, 'pong_us_max': 120, 'tick_ms_max': 2.5, 'display': 'layer/2', 'present_lead_ms': 15.9}",
                 "10:00:02.100 iPad {'ticks1': 57, 'ticks0': 3, 'gap_max': 3, 'pong_us_max': 900, 'tick_ms_max': 9.25, 'display': 'layer/2'}",
                 "10:00:03.100 iPad {'ticks1': 60, 'gap_max': 1, 'pong_us_max': 80, 'tick_ms_max': 1.0, 'display': 'metal/1', 'present_lead_ms': 16.3}"]
        s = measure.summarize_log(lines)
        self.assertEqual((s["rtt_up_ms_p50"], s["rtt_up_ms_p99"], s["rtt_down_ms_p50"], s["rtt_down_ms_p99"]), (1.0, 1.5, 1.0, 7.5))
        self.assertEqual((s["pong_us_max"], s["tick_ms_max"], s["tick_ms_over8_seconds"]), (900, 9.25, 1))
        self.assertEqual(s["display"], "layer/2、metal/1")
        self.assertEqual(s["present_lead_ms_median"], 16.1)                         # 两秒有这一项：15.9、16.3 的中位
        self.assertEqual((s["stall_seconds"], s["stall_per_10min"]), (1, 200.0))    # 3 秒里 1 秒 → 每 10 分钟 200 秒
        text = measure.format_summary(s)
        self.assertIn("心跳下行（iPad→电脑）ms 99%: 7.5", text)
        self.assertIn("iPad 的显示方式/排队深度（统计里报的）: layer/2、metal/1", text)
        self.assertIn("同上，折算成每 10 分钟的秒数: 200.0", text)

    def test_old_log_without_m3_fields_gives_none(self):
        s = measure.summarize_log(M1_LOG.splitlines())
        for key in ("rtt_up_ms_p99", "rtt_down_ms_p99", "pong_us_max", "tick_ms_max", "tick_ms_over8_seconds", "display",
                    "present_lead_ms_median"):
            self.assertIsNone(s[key], key)
        self.assertIsNone(measure.summarize_log([])["stall_per_10min"])

    def test_stall_rate_divides_by_rows_that_carry_gap_max(self):
        lines = ["10:00:01.100 iPad {'ticks1': 60, 'gap_max': 3}",
                 "10:00:02.100 iPad {'ticks1': 60}",
                 "10:00:03.100 iPad {'ticks1': 60, 'gap_max': 0}"]
        s = measure.summarize_log(lines)
        self.assertEqual((s["stall_seconds"], s["stall_per_10min"]), (1, 300.0))    # 2 行带 gap_max：1/2 × 600

    def test_stall_second_counts_gap_of_exactly_three(self):
        lines = [f"10:00:0{i}.000 iPad {{'gap_max': {g}, 'ticks1': 60}}" for i, g in enumerate([2, 3, 4], 1)]
        self.assertEqual(measure.summarize_log(lines)["stall_seconds"], 2)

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


class ModeAwareSummaryTest(unittest.TestCase):
    LOG = ["15:00:00.000 模式 native：2048x1536，30 帧，截屏路径 cpu，编码参数 默认，色彩 (0, 0)",
           "15:00:01.000 iPad {'decode_fps': 30, 'ticks0': 30, 'ticks1': 30, 'ticks2p': 0, 'ticks_step2': 29, 'gap_max': 1}",
           "15:00:02.000 iPad {'decode_fps': 27, 'ticks0': 33, 'ticks1': 27, 'ticks2p': 0, 'ticks_step2': 22, 'gap_max': 3}",
           "15:00:03.000 模式 native：2048x1536，30 帧，截屏路径 cpu，编码参数 默认，色彩 (0, 0)"]

    def test_mode_and_two_tick_ratio(self):
        s = measure.summarize_log(self.LOG)
        self.assertEqual(s["mode"], "native 2048x1536 30 帧")
        self.assertEqual(s["two_tick_ratio"], 0.85)          # (29 + 22) / (120 / 2)
        self.assertEqual(s["one_frame_tick_ratio"], 0.475)
        self.assertEqual((s["fps_below_58"], s["fps_below_28"]), (2, 1))
        text = measure.format_summary(s)
        self.assertIn("模式（日志里出现过的）: native 2048x1536 30 帧", text)
        self.assertIn("每两个刷新周期恰好一帧的占比（30 帧模式看这项）: 0.85", text)

    def test_two_tick_ratio_is_none_when_no_mode_in_the_log_is_30_fps(self):
        # 60 帧会话里「隔一个周期来一帧」只是偶然的卡顿，算成占比会误导；日志里有 30 帧的模式（含回放）才算
        log = [l.replace("30 帧", "60 帧") for l in self.LOG]
        s = measure.summarize_log(log)
        self.assertEqual(s["mode"], "native 2048x1536 60 帧")
        self.assertIsNone(s["two_tick_ratio"])
        self.assertIn("每两个刷新周期恰好一帧的占比（30 帧模式看这项）: None", measure.format_summary(s))
        replay = ["15:00:00.000 模式 replay：2048x1536，30 帧"] + self.LOG[1:3]
        self.assertEqual(measure.summarize_log(replay)["two_tick_ratio"], 0.85)
        mixed = log[:1] + replay                       # 出现过 30 帧的模式就算（不按秒拆）
        self.assertEqual(measure.summarize_log(mixed)["two_tick_ratio"], 0.85)

    def test_old_log_has_no_mode_and_no_two_tick_ratio(self):
        s = measure.summarize_log(["15:00:01.000 iPad {'decode_fps': 60, 'ticks0': 0, 'ticks1': 60, 'ticks2p': 0}"])
        self.assertIsNone(s["mode"])
        self.assertIsNone(s["two_tick_ratio"])


if __name__ == "__main__":
    unittest.main()
