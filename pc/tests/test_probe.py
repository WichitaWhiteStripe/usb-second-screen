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
        t10 = 10 * 16_667
        self.assertIsNone(pr.on_result(10, 250, OFFSET + t10 + 1_000, OFFSET + t10 + 2_000, OFFSET + t10 + 3_000,
                                       OFFSET))                            # 这帧在翻转之前就输出了
        self.assertEqual(pr.samples, [])
        self.assertFalse(pr.done)

    def test_flip_just_after_the_frame_is_not_paired_with_it(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        t10 = 10 * 16_667
        pr.on_flip(t10 + 1_000, True)                                  # 翻转比这帧输出晚 1 ms（在时钟容差内）
        self.assertIsNone(pr.on_result(10, 250, OFFSET + t10 + 2_000, OFFSET + t10 + 3_000, OFFSET + t10 + 4_000,
                                       OFFSET))
        self.assertEqual((pr.samples, pr.dropped_clock, pr.dropped_cross), ([], 0, 0))

    def test_none_offset_is_safe_and_flip_stays_pairable(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        pr.on_flip(500_000, True)
        self.assertIsNone(pr.on_result(31, 250, 1, 2, 3, None))            # 恢复后、下一条应答之前
        self.assertEqual(pr.samples, [])
        self.assertIsNotNone(pr.on_result(31, 250, OFFSET + 600_000, OFFSET + 610_000, OFFSET + 620_000, OFFSET))

    def test_same_seq_in_old_epoch_is_not_paired(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)                                    # 旧世代：seq 0..39，时刻 0..
        base = 10_000_000
        for i in range(40):                                            # 新世代：seq 重新从 0 编号
            pr.on_frame(i, base + i * 16_667, 60000 if i == 5 else 900)
        t_out = base + 5 * 16_667
        pr.on_flip(t_out - 8_000, True)
        s = pr.on_result(5, 200, t_out + 1_000 + OFFSET, t_out + 9_000 + OFFSET, t_out + 20_000 + OFFSET, OFFSET)
        self.assertEqual(s["flip_to_out"], 8_000)
        self.assertEqual(s["out_to_recv"], 1_000)
        self.assertTrue(s["big_frame_agrees"])

    def test_old_epoch_frame_is_not_found_after_reset(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        pr.on_flip(500_000, True)
        pr.on_frame(0, 10_000_000, 60000)                              # 新世代只有首帧；旧世代的 seq 31 不能再被找到
        self.assertIsNone(pr.on_result(31, 250, OFFSET + 600_000, OFFSET + 610_000, OFFSET + 620_000, OFFSET))
        self.assertEqual(pr.samples, [])

    def test_flip_before_encoder_restart_is_dropped_as_cross_epoch(self):
        pr = LatencyProbe(want=1)
        feed_frames(pr, flip_seq=31)
        pr.on_flip(600_000, True)
        base = 10_000_000
        for i in range(10):
            pr.on_frame(i, base + i * 16_667, 900)
        self.assertIsNone(pr.on_result(3, 250, OFFSET + base + 100_000, OFFSET + base + 110_000,
                                       OFFSET + base + 120_000, OFFSET))
        self.assertEqual(pr.samples, [])
        self.assertFalse(pr.done)
        self.assertIn("丢弃：时钟异常 0 条，跨世代 1 条", pr.report())

    def test_clock_anomalies_are_dropped_and_counted(self):
        pr = LatencyProbe(want=1)
        feed_frames(pr, flip_seq=31)
        t_out = 31 * 16_667
        pr.on_flip(t_out - 12_000, True)
        # iPad 的「收完」时刻比电脑输出时刻早 3 秒：对时错了
        self.assertIsNone(pr.on_result(31, 200, t_out - 3_000_000 + OFFSET, t_out + 16_000 + OFFSET,
                                       t_out + 30_000 + OFFSET, OFFSET))
        self.assertEqual(pr.samples, [])
        self.assertFalse(pr.done)
        self.assertIn("丢弃：时钟异常 1 条，跨世代 0 条", pr.report())

    def test_small_negative_segment_within_tolerance_is_kept(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        t_out = 31 * 16_667
        pr.on_flip(t_out - 12_000, True)
        s = pr.on_result(31, 200, t_out - 1_500 + OFFSET, t_out + 16_000 + OFFSET, t_out + 30_000 + OFFSET, OFFSET)
        self.assertEqual(s["out_to_recv"], -1_500)

    def test_nearest_earlier_flip_of_same_direction_is_used(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        t_out = 31 * 16_667
        pr.on_flip(t_out - 100_000, True)
        pr.on_flip(t_out - 50_000, False)
        pr.on_flip(t_out - 12_000, True)
        s = pr.on_result(31, 200, t_out + 2_000 + OFFSET, t_out + 16_000 + OFFSET, t_out + 30_000 + OFFSET, OFFSET)
        self.assertEqual(s["flip_to_out"], 12_000)

    def test_big_frame_must_come_after_the_flip(self):
        pr = LatencyProbe()
        for i in range(40):                                            # 翻转前后各有一个大帧：seq 20 和 seq 31
            pr.on_frame(i, i * 16_667, 60000 if i in (20, 31) else 900)
        t_out = 31 * 16_667
        pr.on_flip(25 * 16_667, True)
        s = pr.on_result(31, 200, t_out + 2_000 + OFFSET, t_out + 16_000 + OFFSET, t_out + 30_000 + OFFSET, OFFSET)
        self.assertTrue(s["big_frame_agrees"])                         # 翻转之前的大帧（seq 20）不能抢走「第一个大帧」

    def test_flip_before_the_first_frame_is_dropped_as_cross_epoch(self):
        pr = LatencyProbe()
        pr.on_flip(0, True)                                            # 探针第一帧到来之前：中间有编码器启动
        for i in range(40):
            pr.on_frame(i, 5_000_000 + i * 16_667, 60000 if i == 20 else 900)
        t_out = 5_000_000 + 20 * 16_667
        self.assertIsNone(pr.on_result(20, 200, t_out + OFFSET + 1_000, t_out + OFFSET + 2_000, t_out + OFFSET + 3_000,
                                       OFFSET))
        self.assertEqual((pr.samples, pr.dropped_cross), ([], 1))

    def test_single_frame_epochs_still_reset(self):
        pr = LatencyProbe()
        pr.on_frame(0, 1_000_000, 60000)                               # 旧世代只有 seq 0
        pr.on_flip(1_001_000, True)
        pr.on_frame(0, 2_000_000, 60000)                               # 新世代也是 seq 0：必须当作重置
        self.assertIsNone(pr.on_result(0, 200, 2_001_000 + OFFSET, 2_002_000 + OFFSET, 2_003_000 + OFFSET, OFFSET))
        self.assertEqual(pr.dropped_cross, 1)

    def test_negative_segment_beyond_tolerance_is_dropped(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        t_out = 31 * 16_667
        pr.on_flip(t_out - 12_000, True)
        self.assertIsNone(pr.on_result(31, 200, t_out - 2_500 + OFFSET, t_out + 16_000 + OFFSET,
                                       t_out + 30_000 + OFFSET, OFFSET))
        self.assertEqual((pr.samples, pr.dropped_clock), ([], 1))

    def test_epoch_first_frame_is_not_the_big_frame(self):
        pr = LatencyProbe()
        for i in range(40):
            pr.on_frame(i, 10_000_000 + i * 16_667, 90000 if i == 0 else (60000 if i == 20 else 900))
        pr.on_flip(10_000_000, True)                                   # 与世代首帧同一时刻；首帧是 IDR，不能算大帧
        t_out = 10_000_000 + 20 * 16_667
        s = pr.on_result(20, 200, t_out + OFFSET + 1, t_out + OFFSET + 2, t_out + OFFSET + 3, OFFSET)
        self.assertTrue(s["big_frame_agrees"])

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
