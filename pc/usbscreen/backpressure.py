"""背压的纯逻辑：未确认帧数、重新对齐的触发条件、降帧率与升回的滞回、重连间隔、限频。不碰网络和时钟。"""
import collections


class Backpressure:
    """一个世代内的积压判断。时刻单位是微秒，由调用方传入。

    非线程安全；跨线程调用时由调用方持锁。
    """

    UNACKED_LIMIT = 6          # 未确认帧数超过它（约 100 ms）……
    UNACKED_HOLD_US = 200_000  # ……并持续这么久，就重新对齐
    OVERFLOW_LIMIT = 3         # 「上一帧还没发完下一帧又来了」累计这么多次，就重新对齐

    def __init__(self):
        self.reset()

    def reset(self):
        """新世代开始时调用。"""
        self.sent = self.acked = -1
        self.overflows = 0
        self._over_since = None

    @property
    def unacked(self):
        return self.sent - self.acked

    def _update(self, now):
        if self.unacked > self.UNACKED_LIMIT:
            if self._over_since is None:
                self._over_since = now
        else:
            self._over_since = None

    def on_sent(self, seq, now):
        self.sent = seq
        self._update(now)

    def on_ack(self, seq, now):
        if self.acked < seq <= self.sent:
            self.acked = seq
        self._update(now)

    def on_overflow(self):
        self.overflows += 1

    def check(self, now):
        """该重新对齐时返回原因（字符串），否则返回 None。"""
        if self.overflows >= self.OVERFLOW_LIMIT:
            return f"发送跟不上：上一帧没发完下一帧又来了，累计 {self.overflows} 次"
        if self._over_since is not None and now - self._over_since >= self.UNACKED_HOLD_US:
            return f"未确认帧数 {self.unacked} 超过 {self.UNACKED_LIMIT} 已持续 {(now - self._over_since) // 1000} ms"
        return None


class FpsPolicy:
    """iPad 持续跟不上时把帧率降到 30，平稳 5 分钟后升回最高档。时刻单位是秒。不设中间档。

    top 是这种模式的最高帧率（smooth、native 都是 60；按 30 帧回放时是 30）。top 不高于 30 或 adaptive=False 时永远不变。
    非线程安全；跨线程调用时由调用方持锁。
    """

    LOW = 30
    WINDOW_S = 60.0       # 这么长时间内……
    REALIGNS = 2          # ……重新对齐达到这么多次，且 iPad「在解码中的帧数」持续 ≥ INFLIGHT，就降
    INFLIGHT = 3
    CALM_S = 300.0        # 连续这么久没有积压，升回最高档
    THERMAL_SERIOUS = 2   # iPad 发热状态达到「严重」（ProcessInfo.thermalState 的 serious）也降

    def __init__(self, top=60, adaptive=True):
        self.top = self.fps = top
        self._adaptive = adaptive and top > self.LOW
        self._realigns = collections.deque()
        self._inflight = collections.deque(maxlen=3)  # 最近 3 条统计里的 inflight_max
        self._thermal = 0
        self._calm_since = None

    def on_stats(self, inflight_max, thermal, now):
        """每收到一条 iPad 统计调用一次。帧率变了返回 True。"""
        self._inflight.append(inflight_max)
        self._thermal = thermal
        if thermal >= self.THERMAL_SERIOUS and self.fps == self.top:
            return self._down(now)
        return False

    def on_realign(self, now):
        """每次因积压重新对齐后调用。帧率变了返回 True。"""
        self._realigns.append(now)
        while now - self._realigns[0] > self.WINDOW_S:
            self._realigns.popleft()
        self._calm_since = now
        busy = len(self._inflight) == self._inflight.maxlen and min(self._inflight) >= self.INFLIGHT
        if self.fps == self.top and len(self._realigns) >= self.REALIGNS and busy:
            return self._down(now)
        return False

    def on_second(self, backlog, now):
        """每秒调用一次；backlog 表示这一秒里未确认帧数超过了上限。帧率变了返回 True。"""
        if self.fps == self.top:
            return False
        if backlog or self._thermal >= self.THERMAL_SERIOUS:
            self._calm_since = now
        elif now - self._calm_since >= self.CALM_S:
            self.fps = self.top
            self._realigns.clear()
            return True
        return False

    def _down(self, now):
        if not self._adaptive:
            return False
        self.fps = self.LOW
        self._calm_since = now
        return True


def retry_delay(elapsed_s):
    """断开后已经过了 elapsed_s 秒，下一次重连前等多久：前 2 秒每 100 ms，之后 10 秒每 250 ms，再之后每 1 秒。"""
    if elapsed_s < 2:
        return 0.1
    if elapsed_s < 12:
        return 0.25
    return 1.0


class Throttle:
    """同一条提示至少隔 interval_s 秒才再记一次。"""

    def __init__(self, interval_s):
        self._interval = interval_s
        self._last = None

    def ok(self, now):
        if self._last is not None and now - self._last < self._interval:
            return False
        self._last = now
        return True
