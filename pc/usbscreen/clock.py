"""本端单调时钟（微秒）和靠心跳估算两端时钟偏移。"""
import collections
import time


def now_us():
    return time.perf_counter_ns() // 1000


class ClockSync:
    """offset_us = 对方时钟 − 本端时钟。每次心跳应答给一个样本，取最近 keep 次里往返最短的那次。

    非线程安全；跨线程调用时由调用方持锁。
    """

    def __init__(self, keep=10):
        self._samples = collections.deque(maxlen=keep)  # (往返微秒, 偏移微秒)

    def reset(self):
        """清掉所有样本（iPad 挂起恢复后，之前的样本和挂起期间排队的应答都会让偏移失真）。"""
        self._samples.clear()

    def on_pong(self, t_send, t_rx_remote, t_now):
        """t_send：本端发请求的时刻；t_rx_remote：对方收到请求的时刻（对方时钟）；t_now：本端收到应答的时刻。

        返回这次往返的微秒数；时刻对不上（往返为负）返回 None，不计入样本。
        """
        rtt = t_now - t_send
        if rtt < 0:
            return None
        self._samples.append((rtt, t_rx_remote - (t_send + rtt // 2)))
        return rtt

    @property
    def offset_us(self):
        return min(self._samples)[1] if self._samples else None

    def to_local(self, t_remote):
        """对方时钟的时刻 → 本端时钟的时刻；还没有样本时返回 None。"""
        off = self.offset_us
        return None if off is None else t_remote - off
