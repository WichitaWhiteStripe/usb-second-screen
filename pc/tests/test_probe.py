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

    def test_none_offset_is_safe_and_flip_stays_pairable(self):
        pr = LatencyProbe()
        feed_frames(pr, flip_seq=31)
        pr.on_flip(500_000, True)
        self.assertIsNone(pr.on_result(31, 250, 1, 2, 3, None))            # 恢复后、下一条应答之前
        self.assertEqual(pr.samples, [])
        self.assertIsNotNone(pr.on_result(31, 250, OFFSET + 600_000, OFFSET + 610_000, OFFSET + 620_000, OFFSET))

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
