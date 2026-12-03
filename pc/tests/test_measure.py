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
        self.assertEqual(len(text.splitlines()), len(measure.LABELS))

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

if __name__ == "__main__":
    unittest.main()
