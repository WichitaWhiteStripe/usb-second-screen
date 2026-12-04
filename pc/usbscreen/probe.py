"""带内视频延迟探测的纯计算：把「翻转时刻」「电脑发出的帧」「iPad 的亮度回报」配成一条条延迟样本。"""
import collections
import statistics
import threading

from .measure import percentile

SEGMENTS = [("flip_to_out", "翻转 → 编码输出"), ("out_to_recv", "编码输出 → iPad 收完"),
            ("recv_to_decoded", "收完 → 解码完"), ("decoded_to_present", "解码完 → 提交显示"),
            ("total", "合计：翻转 → 提交显示")]


SEGMENT_KEYS = [k for k, _ in SEGMENTS]
CLOCK_TOLERANCE_US = 2000  # 对时有误差，各段允许略小于 0；再小就是时钟不对


class LatencyProbe:
    """时刻单位都是微秒。on_flip / on_frame / on_result 分别在窗口线程、画面发送线程、控制读线程里调用。"""

    def __init__(self, want=200):
        self.want = want
        self.samples = []
        self._lock = threading.Lock()
        self._flips = collections.deque(maxlen=8)     # (翻转调用返回的时刻（电脑时钟）, 翻成白色?)
        self._frames = collections.deque(maxlen=600)  # 当前世代的 (seq, t_out, 字节数)；seq 每个世代从 0 重编号
        self._first_seq = None                        # 当前世代首帧的 seq（IDR，必然是大帧，交叉检查要跳过）
        self._reset_t = None                          # 当前世代首帧的 t_out（含第一个世代；之前的翻转配不上）
        self.dropped_clock = 0                        # 因时钟异常丢弃的条数
        self.dropped_cross = 0                        # 因翻转与帧之间夹着编码器重启丢弃的条数

    @property
    def done(self):
        return len(self.samples) >= self.want

    def on_flip(self, t0_us, white):
        with self._lock:
            self._flips.append((t0_us, white))

    def on_frame(self, seq, t_out_us, size):
        with self._lock:
            if self._frames and seq <= self._frames[-1][0]:  # seq 没有接着往上：新世代，旧帧不能再用
                self._frames.clear()
            if not self._frames:                             # 每个世代（含第一个）的首帧：记下重置时刻
                self._reset_t = t_out_us
                self._first_seq = seq
            self._frames.append((seq, t_out_us, size))

    def on_result(self, seq, luma, t_recv, t_decoded, t_present, offset_us):
        """iPad 报告：第 seq 帧让画面中心亮度跨过了中点。三个时刻是 iPad 时钟；offset_us = iPad 时钟 − 电脑时钟。

        配上了返回样本字典并记入 samples；配不上（没有对时、找不到那一帧或对应的翻转、帧没显示）返回 None。
        """
        if offset_us is None or not t_present:
            return None
        white = luma >= 128
        with self._lock:
            frames = list(self._frames)
            t_out = next((t for s, t, _ in reversed(frames) if s == seq), None)
            if t_out is None:
                return None
            flip = next((f for f in reversed(self._flips) if f[0] <= t_out and f[1] == white), None)
            if flip is None:
                return None
            consumed = flip[0]
            while self._flips and self._flips[0][0] <= consumed:
                self._flips.popleft()
            if self._reset_t is not None and flip[0] < self._reset_t:
                self.dropped_cross += 1
                return None
            recv, decoded, present = t_recv - offset_us, t_decoded - offset_us, t_present - offset_us
            sample = {"flip_to_out": t_out - flip[0], "out_to_recv": recv - t_out, "recv_to_decoded": decoded - recv,
                      "decoded_to_present": present - decoded, "total": present - flip[0],
                      "big_frame_agrees": _first_big_frame(frames, flip[0], self._first_seq) == seq}
            if sample["total"] <= 0 or any(sample[k] < -CLOCK_TOLERANCE_US for k in SEGMENT_KEYS):
                self.dropped_clock += 1
                return None
            self.samples.append(sample)
            return sample

    def report(self):
        """每段的中位、95%、99%（毫秒）。"""
        n = len(self.samples)
        lines = [f"带内视频延迟：{n} 次翻转"]
        for key, label in SEGMENTS:
            v = [s[key] / 1000 for s in self.samples]
            if v:
                lines.append(f"{label}: 中位 {percentile(v, 50):.1f} ms，95% {percentile(v, 95):.1f} ms，"
                             f"99% {percentile(v, 99):.1f} ms")
        agree = sum(1 for s in self.samples if s["big_frame_agrees"])
        lines.append(f"翻转后第一个大帧与 iPad 报的帧一致：{agree}/{n}")
        lines.append(f"丢弃：时钟异常 {self.dropped_clock} 条，跨世代 {self.dropped_cross} 条")
        return "\n".join(lines)


def _first_big_frame(frames, t0, first_seq):
    """t0 之后第一个「明显比前面大」的帧的序号：字节数 ≥ 它前面 30 帧中位数的 3 倍。找不到返回 None。

    frames 只含当前世代；世代首帧（first_seq）是 IDR，既不当候选也不进中位数；前面没有帧就不判。
    """
    for i, (seq, t_out, size) in enumerate(frames):
        if t_out <= t0 or seq == first_seq:
            continue
        prev = [s for q, _, s in frames[max(0, i - 30):i] if q != first_seq]
        if prev and size >= 3 * statistics.median(prev):
            return seq
    return None
