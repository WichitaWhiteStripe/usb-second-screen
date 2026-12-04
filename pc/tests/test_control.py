import socket
import threading
import time
import unittest

from usbscreen import control, protocol as p
from usbscreen.measure import SecondStats

IPAD_HELLO = {"protocol": 2, "role": "control", "build": "t", "model": "iPad4,1", "os": "12.5.7",
              "screen": [2048, 1536], "refresh": 60, "wifi_ip": "", "features": []}


def read_msgs(sock, want, timeout=3.0, skip=()):
    """从假 iPad 这头读，直到凑够 want 条（skip 里的类型不算）。"""
    r, out, end = p.MessageReader(), [], time.time() + timeout
    while len(out) < want and time.time() < end:
        sock.settimeout(0.2)
        try:
            data = sock.recv(65536)
        except socket.timeout:
            continue
        if not data:
            break
        out += [m for m in r.feed(data) if m[0] not in skip]
    return out


class HandshakeTest(unittest.TestCase):
    def setUp(self):
        self.pc, self.ipad = socket.socketpair()
        self.addCleanup(self.pc.close)
        self.addCleanup(self.ipad.close)

    def test_sends_hello_and_returns_peer_hello_and_following_messages(self):
        self.ipad.sendall(p.pack_hello(IPAD_HELLO) + p.pack(p.PING, 1, 5) + b"\x05\x00")
        hello, reader, pending = control.handshake(self.pc, p.ROLE_CONTROL, "00112233aabbccdd", "dev")
        self.assertEqual(hello["model"], "iPad4,1")
        self.assertEqual(pending, [(p.PING, p.pack(p.PING, 1, 5)[5:])])
        self.assertEqual(reader.feed(b"\x00\x00\x02{}"), [(p.STATS, b"{}")])   # 半条消息留在 reader 里
        (mtype, payload), = read_msgs(self.ipad, 1)
        self.assertEqual(mtype, p.HELLO)
        self.assertEqual(p.unpack_hello(payload), {"protocol": 2, "role": "control", "session": "00112233aabbccdd",
                                                   "build": "dev", "features": []})

    def test_extra_fields_ride_along_but_cannot_override_the_fixed_ones(self):
        self.ipad.sendall(p.pack_hello(IPAD_HELLO))
        control.handshake(self.pc, p.ROLE_CONTROL, "s1", "dev", extra={"display": "metal", "queue": 1, "role": "video",
                                                                       "protocol": 9})
        (_, payload), = read_msgs(self.ipad, 1)
        self.assertEqual(p.unpack_hello(payload), {"protocol": 2, "role": "control", "session": "s1", "build": "dev",
                                                   "features": [], "display": "metal", "queue": 1})

    def test_old_app_without_hello_times_out(self):
        t0 = time.time()
        with self.assertRaises(control.HelloTimeout):
            control.handshake(self.pc, p.ROLE_CONTROL, "s", "dev", timeout=0.2)
        self.assertLess(time.time() - t0, 1.0)

    def test_first_message_not_hello(self):
        self.ipad.sendall(p.encode(p.STATS, b"{}"))
        with self.assertRaises(control.OldPeer) as cm:
            control.handshake(self.pc, p.ROLE_CONTROL, "s", "dev")
        self.assertIsInstance(cm.exception, control.HelloTimeout)
        self.assertEqual(cm.exception.mtype, p.STATS)

    def test_hello_with_bad_content_is_protocol_error(self):
        self.ipad.sendall(p.encode(p.HELLO, b"not json"))
        with self.assertRaises(p.ProtocolError):
            control.handshake(self.pc, p.ROLE_CONTROL, "s", "dev")

    def test_version_mismatch_says_bye(self):
        self.ipad.sendall(p.pack_hello(dict(IPAD_HELLO, protocol=3)))
        with self.assertRaises(control.VersionMismatch) as cm:
            control.handshake(self.pc, p.ROLE_CONTROL, "s", "dev")
        self.assertEqual(cm.exception.remote, 3)
        msgs = read_msgs(self.ipad, 2)
        self.assertEqual(p.unpack_bye(msgs[1][1])[0], p.BYE_VERSION)

    def test_peer_closes_before_hello(self):
        self.ipad.close()
        with self.assertRaises(ConnectionError):
            control.handshake(self.pc, p.ROLE_CONTROL, "s", "dev")


class ChannelTest(unittest.TestCase):
    def setUp(self):
        self.pc, self.ipad = socket.socketpair()
        self.logs, self.got, self.stats, self.seconds = [], [], SecondStats(), []
        handlers = {p.STATS: lambda b: self.got.append(("stats", b)), p.ACK: lambda b: p.unpack(p.ACK, b)}
        self.ch = control.ControlChannel(self.pc, p.MessageReader(), [], self.logs.append, handlers, self.stats,
                                         on_second=lambda: self.seconds.append(1))
        self.threads = [threading.Thread(target=self.ch.run_reader), threading.Thread(target=self.ch.run_sender)]

    def start(self):
        for t in self.threads:
            t.start()

    def tearDown(self):
        self.ch.end("测试结束")
        for t in self.threads:
            if t.ident is not None:
                t.join(3)
                self.assertFalse(t.is_alive())
        self.pc.close()
        self.ipad.close()

    def test_ping_gets_pong_with_receive_time_and_pong_gets_nothing(self):
        self.start()
        first = read_msgs(self.ipad, 1)                       # 电脑自己的第一条心跳请求
        self.assertEqual(first[0][0], p.PING)
        self.ipad.sendall(p.pack(p.PING, 9, 1234))
        mtype, payload = read_msgs(self.ipad, 1, skip=(p.PING,))[0]
        seq, t, t_rx = p.unpack(p.PONG, payload)
        self.assertEqual((mtype, seq, t), (p.PONG, 9, 1234))
        self.assertGreater(t_rx, 0)
        self.ipad.sendall(p.pack(p.PONG, 99, 1, 2))           # 应答不引出任何东西
        self.assertEqual(read_msgs(self.ipad, 1, timeout=0.4, skip=(p.PING,)), [])

    def test_pings_every_second_and_pong_feeds_clock_and_rtt(self):
        self.ch.PING_INTERVAL = 0.1
        self.start()
        payload = read_msgs(self.ipad, 1)[0][1]
        seq, t = p.unpack(p.PING, payload)
        self.assertEqual(seq, 1)
        self.ipad.sendall(p.pack(p.PONG, seq, t, t + 7_000_000))
        time.sleep(0.3)
        self.assertAlmostEqual(self.ch.clock.offset_us, 7_000_000, delta=200_000)
        self.assertEqual(len(self.stats.take()["rtt_ms"]), 1)
        self.assertGreaterEqual(len(self.seconds), 2)

    def test_round_trip_is_split_into_up_and_down_legs(self):
        self.ch.PING_INTERVAL = 60
        self.start()
        seq, t = p.unpack(p.PING, read_msgs(self.ipad, 1)[0][1])
        self.ipad.sendall(p.pack(p.PONG, seq, t, t + 7_000_000))          # 第一条立刻回：对时偏移由它定，两程各半
        time.sleep(0.2)
        self.ch.ping()
        seq, t = p.unpack(p.PING, read_msgs(self.ipad, 1)[0][1])
        time.sleep(0.15)                                                   # iPad「收到」得很快，应答却晚了 150 ms 才回
        self.ipad.sendall(p.pack(p.PONG, seq, t, t + 7_000_000 + 1000))
        time.sleep(0.2)
        d = self.stats.take()
        rtt, up, down = d["rtt_ms"], d["rtt_up_ms"], d["rtt_down_ms"]
        self.assertEqual((len(rtt), len(up), len(down)), (2, 2, 2))
        for r, u, dn in zip(rtt, up, down):
            self.assertAlmostEqual(u + dn, r, delta=0.02)                  # 两程加起来就是往返
        self.assertAlmostEqual(up[0], rtt[0] / 2, delta=0.02)
        self.assertLess(up[1], 20)                                         # 慢的那条：慢在下行
        self.assertGreater(down[1], 130)

    def test_ping_callback_and_rtt_skip(self):
        self.ch.PING_INTERVAL = 60
        self.start()
        read_msgs(self.ipad, 1)
        self.ch.skip_rtt_before_next_ping()
        self.ipad.sendall(p.pack(p.PONG, 1, 0, 0))            # 暂停前发的那条：不计入往返
        fired = threading.Event()
        self.ch.ping(on_pong=fired.set)
        payload = read_msgs(self.ipad, 1)[0][1]
        seq, t = p.unpack(p.PING, payload)
        self.ipad.sendall(p.pack(p.PONG, seq, t, t))
        self.assertTrue(fired.wait(2))
        self.assertEqual(len(self.stats.take().get("rtt_ms", [])), 1)

    def test_cursor_latest_wins_with_timestamp_and_not_while_paused(self):
        self.ch.PING_INTERVAL = 60
        self.start()
        read_msgs(self.ipad, 1)
        self.ch.paused = True
        self.ch.on_move(0.1, 0.2, True)
        self.assertEqual(read_msgs(self.ipad, 1, timeout=0.3), [])
        self.ch.on_move(0.3, 0.4, False)
        self.ch.paused = False
        self.ch.resend_cursor()
        mtype, payload = read_msgs(self.ipad, 1)[-1]
        x, y, visible, t = p.unpack(p.CURSOR, payload)
        self.assertEqual((mtype, round(x, 3), round(y, 3), visible), (p.CURSOR, 0.3, 0.4, 0))
        self.assertGreater(t, 0)

    def test_on_move_never_blocks_even_when_send_lock_is_held(self):
        with self.ch._lock:
            th = threading.Thread(target=self.ch.on_move, args=(0.5, 0.5, True))
            th.start()
            th.join(0.5)
            self.assertFalse(th.is_alive())

    def test_cursor_timestamp_between_before_and_after_call(self):
        self.ch.PING_INTERVAL = 60
        self.start()
        read_msgs(self.ipad, 1)
        before = control.now_us()
        self.ch.on_move(0.5, 0.5, True)
        after = control.now_us()
        mtype, payload = read_msgs(self.ipad, 1, skip=(p.PING,))[0]
        self.assertEqual(mtype, p.CURSOR)
        t = p.unpack(p.CURSOR, payload)[3]
        self.assertTrue(before <= t <= after, (before, t, after))

    def test_cursor_after_unpause_needs_resend(self):
        self.ch.PING_INTERVAL = 60
        self.start()
        read_msgs(self.ipad, 1)
        self.ch.paused = True
        self.ch.on_move(0.5, 0.5, True)
        time.sleep(0.3)
        self.ch.paused = False
        self.assertEqual(read_msgs(self.ipad, 1, timeout=0.3), [])
        self.ch.resend_cursor()
        self.assertEqual(read_msgs(self.ipad, 1)[0][0], p.CURSOR)

    def test_end_wakes_both_threads_promptly(self):
        self.start()
        time.sleep(0.1)
        self.ch.end("x")
        for t in self.threads:
            t.join(0.5)
            self.assertFalse(t.is_alive())

    def test_on_second_exception_ends_with_reason(self):
        def boom():
            raise ValueError("bad")
        self.ch.on_second = boom
        self.start()
        self.assertTrue(self.ch.stop.wait(2))
        self.assertIn("ValueError", self.ch.end_reason)

    def test_stale_pong_after_skip_does_not_feed_clock_or_rtt(self):
        self.ch.PING_INTERVAL = 60
        self.start()
        payload = read_msgs(self.ipad, 1)[0][1]
        seq, t = p.unpack(p.PING, payload)
        self.ipad.sendall(p.pack(p.PONG, seq, t, t))
        time.sleep(0.2)
        self.assertIsNotNone(self.ch.clock.offset_us)
        self.stats.take()
        self.ch.skip_rtt_before_next_ping()
        self.assertIsNone(self.ch.clock.offset_us)
        self.ipad.sendall(p.pack(p.PONG, seq, t, t + 9_000_000))   # 暂停前发的请求的迟到应答
        time.sleep(0.3)
        self.assertIsNone(self.ch.clock.offset_us)
        self.assertEqual(self.stats.take().get("rtt_ms", []), [])

    def test_pong_while_paused_does_not_feed_clock_or_rtt_but_still_fires_callback(self):
        self.ch.PING_INTERVAL = 60
        self.start()
        payload = read_msgs(self.ipad, 1)[0][1]
        seq, t = p.unpack(p.PING, payload)
        self.ch.paused = True                                      # iPad 说了「暂停」
        fired = threading.Event()
        self.ch.ping(on_pong=fired.set)
        seq2, t2 = p.unpack(p.PING, read_msgs(self.ipad, 1)[0][1])
        # iPad 挂起后回来，先补回暂停期间攒下的应答，「恢复」还没到：往返里含着挂起的时长
        self.ipad.sendall(p.pack(p.PONG, seq, t, t + 9_000_000) + p.pack(p.PONG, seq2, t2, t2 + 9_000_000))
        self.assertTrue(fired.wait(2))                             # 回调照调
        self.assertIsNone(self.ch.clock.offset_us)
        self.assertEqual(self.stats.take().get("rtt_ms", []), [])
        self.ch.paused = False                                     # 恢复之后的应答照常计入
        self.ch.skip_rtt_before_next_ping()
        fired.clear()
        self.ch.ping(on_pong=fired.set)
        seq3, t3 = p.unpack(p.PING, read_msgs(self.ipad, 1)[0][1])
        self.ipad.sendall(p.pack(p.PONG, seq3, t3, t3))
        self.assertTrue(fired.wait(2))
        self.assertIsNotNone(self.ch.clock.offset_us)
        self.assertEqual(len(self.stats.take().get("rtt_ms", [])), 1)

    def test_handlers_get_messages_unknown_types_skipped_bad_payload_logged(self):
        self.start()
        self.ipad.sendall(p.encode(200, b"future") + p.encode(p.ACK, b"\x00") + p.encode(p.STATS, b"{}"))
        time.sleep(0.3)
        self.assertEqual(self.got, [("stats", b"{}")])
        self.assertTrue(any("类型 12" in l and "已忽略" in l for l in self.logs))
        self.assertFalse(self.ch.stop.is_set())

    def test_three_seconds_of_silence_ends_with_reason_but_not_while_paused(self):
        self.ch.TIMEOUT = 0.3
        self.ch.PING_INTERVAL = 60
        self.ch.paused = True
        self.start()
        time.sleep(0.8)
        self.assertFalse(self.ch.stop.is_set())
        self.ch.paused = False
        self.assertTrue(self.ch.stop.wait(2))
        self.assertIn("心跳超时", self.ch.end_reason)

    def test_peer_close_ends_promptly(self):
        self.start()
        t0 = time.time()
        self.ipad.close()
        self.assertTrue(self.ch.stop.wait(2))
        self.assertLess(time.time() - t0, 1.0)
        self.assertRegex(self.ch.end_reason, "关闭了控制连接|读取中断|发送失败")  # 对端带着未读数据关闭时系统报的是连接重置

    def test_oversized_message_ends_with_protocol_reason(self):
        self.start()
        self.ipad.sendall(b"\x05" + (p.MAX_LEN + 1).to_bytes(4, "big"))
        self.assertTrue(self.ch.stop.wait(2))
        self.assertIn("不符合协议", self.ch.end_reason)

    def test_handler_exception_ends_with_reason(self):
        self.ch.handlers[p.RESUME] = lambda b: 1 / 0
        self.start()
        self.ipad.sendall(p.encode(p.RESUME))
        self.assertTrue(self.ch.stop.wait(2))
        self.assertIn("ZeroDivisionError", self.ch.end_reason)


if __name__ == "__main__":
    unittest.main()
