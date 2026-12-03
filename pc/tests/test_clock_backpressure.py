import unittest

from usbscreen import clock
from usbscreen.backpressure import Backpressure, FpsPolicy, Throttle, retry_delay


class ClockSyncTest(unittest.TestCase):
    def test_offset_from_four_timestamps(self):
        c = clock.ClockSync()
        self.assertIsNone(c.offset_us)
        self.assertIsNone(c.to_local(5))
        # 本端 1000 发，对方时钟 501500 收到，本端 2000 收到应答：往返 1000，中点 1500，偏移 500000
        self.assertEqual(c.on_pong(1000, 501_500, 2000), 1000)
        self.assertEqual(c.offset_us, 500_000)
        self.assertEqual(c.to_local(501_500), 1500)

    def test_shortest_round_trip_of_last_ten_wins(self):
        c = clock.ClockSync()
        c.on_pong(0, 100_050, 100)      # 往返 100，偏移 100000
        c.on_pong(1000, 109_000, 9000)  # 往返 8000，偏移 104000：样本差，不采用
        self.assertEqual(c.offset_us, 100_000)
        for i in range(10):             # 再来 10 个往返 300 的样本，把往返 100 的那个挤出窗口
            c.on_pong(10_000 * i, 10_000 * i + 200_150, 10_000 * i + 300)
        self.assertEqual(c.offset_us, 200_000)

    def test_negative_round_trip_is_ignored(self):
        c = clock.ClockSync()
        self.assertIsNone(c.on_pong(5000, 1, 4000))
        self.assertIsNone(c.offset_us)

    def test_reset_makes_next_sample_alone_decide(self):
        c = clock.ClockSync()
        c.on_pong(0, 100_050, 100)      # 往返 100，偏移 100000
        c.reset()
        self.assertIsNone(c.offset_us)
        self.assertIsNone(c.to_local(5))
        c.on_pong(1000, 509_000, 9000)  # 往返 8000，偏移 504000
        self.assertEqual(c.offset_us, 504_000)

    def test_now_us_is_monotonic_microseconds(self):
        a = clock.now_us()
        b = clock.now_us()
        self.assertIsInstance(a, int)
        self.assertGreaterEqual(b, a)


class BackpressureTest(unittest.TestCase):
    def test_no_realign_while_acks_keep_up(self):
        b = Backpressure()
        for seq in range(100):
            b.on_sent(seq, seq * 16_667)
            b.on_ack(seq, seq * 16_667 + 15_000)
            self.assertIsNone(b.check(seq * 16_667 + 15_000))
        self.assertEqual(b.unacked, 0)

    def test_unacked_over_6_for_200ms_triggers(self):
        b = Backpressure()
        for seq in range(7):
            b.on_sent(seq, 1000 * seq)
        self.assertEqual(b.unacked, 7)          # 第 7 帧发出时（时刻 6000）开始超限
        self.assertIsNone(b.check(6000 + 199_999))
        self.assertIn("未确认帧数 7", b.check(6000 + 200_000))

    def test_exactly_6_unacked_never_triggers(self):
        b = Backpressure()
        for seq in range(6):
            b.on_sent(seq, 0)
        self.assertEqual(b.unacked, 6)
        self.assertIsNone(b.check(10_000_000))

    def test_ack_that_brings_it_back_resets_the_timer(self):
        b = Backpressure()
        for seq in range(8):
            b.on_sent(seq, 0)
        b.on_ack(1, 150_000)                     # 未确认降到 6
        self.assertIsNone(b.check(400_000))
        b.on_sent(8, 400_000)                    # 又超限，重新计时
        self.assertIsNone(b.check(599_999))
        self.assertIsNotNone(b.check(600_000))

    def test_old_ack_does_not_move_backwards(self):
        b = Backpressure()
        b.on_sent(5, 0)
        b.on_ack(4, 0)
        b.on_ack(2, 0)
        self.assertEqual(b.acked, 4)

    def test_ack_above_sent_is_ignored(self):
        b = Backpressure()
        b.on_sent(3, 0)
        b.on_ack(9, 0)
        self.assertEqual(b.acked, -1)
        self.assertEqual(b.unacked, 4)
        b.on_ack(3, 0)
        self.assertEqual(b.unacked, 0)

    def test_three_overflows_trigger_and_reset_clears(self):
        b = Backpressure()
        b.on_overflow()
        b.on_overflow()
        self.assertIsNone(b.check(0))
        b.on_overflow()
        self.assertIn("累计 3 次", b.check(0))
        b.reset()
        self.assertIsNone(b.check(0))
        self.assertEqual((b.sent, b.acked, b.overflows), (-1, -1, 0))


class FpsPolicyTest(unittest.TestCase):
    def busy(self, f, now=0.0):
        for _ in range(3):
            f.on_stats(3, 0, now)

    def test_two_realigns_in_60s_with_busy_decoder_drop_to_30(self):
        f = FpsPolicy()
        self.busy(f)
        self.assertFalse(f.on_realign(10.0))
        self.assertTrue(f.on_realign(69.0))
        self.assertEqual(f.fps, 30)

    def test_realigns_more_than_60s_apart_do_not_drop(self):
        f = FpsPolicy()
        self.busy(f)
        f.on_realign(10.0)
        self.assertFalse(f.on_realign(71.0))
        self.assertEqual(f.fps, 60)

    def test_idle_decoder_does_not_drop(self):
        f = FpsPolicy()
        for v in (3, 3, 2):
            f.on_stats(v, 0, 0.0)
        f.on_realign(1.0)
        self.assertFalse(f.on_realign(2.0))
        self.assertEqual(f.fps, 60)

    def test_back_to_60_after_five_calm_minutes_with_hysteresis(self):
        f = FpsPolicy()
        self.busy(f)
        f.on_realign(0.0)
        f.on_realign(1.0)
        self.assertFalse(f.on_second(False, 300.0))
        self.assertFalse(f.on_second(True, 300.5))   # 有积压：重新计 5 分钟
        self.assertFalse(f.on_second(False, 600.0))
        self.assertTrue(f.on_second(False, 600.5))
        self.assertEqual(f.fps, 60)
        self.assertFalse(f.on_second(False, 9999.0))  # 已是 60，不再报变化

    def test_serious_thermal_drops_and_blocks_the_way_back(self):
        f = FpsPolicy()
        self.assertFalse(f.on_stats(0, 1, 0.0))
        self.assertTrue(f.on_stats(0, 2, 1.0))
        self.assertEqual(f.fps, 30)
        self.assertFalse(f.on_second(False, 1000.0))  # 还在发热
        f.on_stats(0, 0, 1000.0)
        self.assertFalse(f.on_second(False, 1299.0))
        self.assertTrue(f.on_second(False, 1300.0))


class ReconnectTest(unittest.TestCase):
    def test_retry_delay_schedule(self):
        self.assertEqual([retry_delay(t) for t in (0, 1.99, 2, 11.99, 12, 500)], [0.1, 0.1, 0.25, 0.25, 1.0, 1.0])

    def test_throttle_once_per_interval(self):
        t = Throttle(60)
        self.assertEqual([t.ok(x) for x in (0, 1, 59.9, 60, 61, 120)], [True, False, False, True, False, True])


class FpsPolicyTopTest(unittest.TestCase):
    def test_native_mode_starts_at_30_and_never_changes(self):
        f = FpsPolicy(top=30)
        self.assertEqual((f.top, f.fps), (30, 30))
        self.assertFalse(f.on_stats(5, 3, 0.0))            # 发热「危急」也不再降
        for t in (1.0, 2.0, 3.0):
            f.on_stats(5, 0, t)
        self.assertFalse(f.on_realign(4.0))
        self.assertFalse(f.on_realign(5.0))
        self.assertFalse(f.on_second(False, 1000.0))
        self.assertEqual(f.fps, 30)

    def test_non_adaptive_keeps_fps_even_above_30(self):
        f = FpsPolicy(top=40, adaptive=False)
        self.assertFalse(f.on_stats(5, 2, 0.0))
        self.assertEqual(f.fps, 40)

    def test_top_60_goes_down_and_comes_back_to_top(self):
        f = FpsPolicy(top=60)
        self.assertTrue(f.on_stats(0, 2, 0.0))
        self.assertEqual(f.fps, 30)
        f.on_stats(0, 0, 1.0)
        self.assertFalse(f.on_second(False, 200.0))
        self.assertTrue(f.on_second(False, 301.0))
        self.assertEqual(f.fps, 60)


    def test_top_45_goes_down_to_low_and_comes_back_to_45(self):
        f = FpsPolicy(top=45)
        self.assertTrue(f.on_stats(0, 2, 0.0))
        self.assertEqual(f.fps, 30)
        f.on_stats(0, 0, 1.0)
        self.assertFalse(f.on_second(False, 200.0))
        self.assertTrue(f.on_second(False, 301.0))
        self.assertEqual(f.fps, 45)


if __name__ == "__main__":
    unittest.main()
