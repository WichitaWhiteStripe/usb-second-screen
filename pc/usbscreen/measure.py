"""测量里的纯计算：分位数、每秒统计、日志汇总。只用标准库，WSL 和 Windows 都能跑。"""
import ast
import json
import math
import re
import statistics


HOOK_MS_MAX_VALID = 60000  # 合成 SendInput 事件的时间戳取模后会出现约 4.29e9，丢掉


def percentile(values, p):
    """最近秩法分位数，p 取 0~100；空列表返回 None。"""
    if not values:
        return None
    s = sorted(values)
    return s[max(1, math.ceil(p / 100 * len(s))) - 1]


class SecondStats:
    """按名字攒数值，每秒取走一次。

    add 可能在鼠标钩子线程里调用，所以不加锁：只做一次字典查找和一次 list.append。
    take 与 add 撞上时，那一个值可能记到上一秒，可以接受。
    """

    def __init__(self):
        self._d = {}

    def add(self, key, value):
        self._d.setdefault(key, []).append(value)

    def take(self):
        d, self._d = self._d, {}
        return d


_LINE = re.compile(r"^\d\d:\d\d:\d\d(?:\.\d{3})? (iPad|PC) (\{.*\})\s*$")
_MODE = re.compile(r"模式 (\w+)：(\d+)x(\d+)，(\d+) 帧")
_EVENT = re.compile(r"(重新对齐（第 \d+ 次）|(?:恢复|连接)[^：]*：(?:光标确认|首帧显示) \d+ ms|iPad 要完整帧：|会话结束：)")


def parse_log(lines):
    """读 usbscreen 的日志行，返回 (iPad 每秒统计的字典列表, 电脑端各项数值的合并列表, 读到的行数, 坏行数)。

    认两种行：`HH:MM:SS iPad {...}`（Python 字典写法）和 `HH:MM:SS PC {...}`（JSON，值是列表）。
    """
    ipad, pc = [], {}
    read = bad = 0
    for line in lines:
        read += 1
        m = _LINE.match(line)
        if not m:
            if _EVENT.search(line):
                pc.setdefault("events", []).append(line.strip())
            mode = _MODE.search(line)
            if mode:
                pc.setdefault("modes", []).append(f"{mode.group(1)} {mode.group(2)}x{mode.group(3)} {mode.group(4)} 帧")
            continue
        try:
            d = ast.literal_eval(m.group(2)) if m.group(1) == "iPad" else json.loads(m.group(2))
        except (ValueError, SyntaxError):
            bad += 1
            continue
        if not isinstance(d, dict):
            bad += 1
        elif m.group(1) == "iPad":
            ipad.append(d)
        else:
            for k, v in d.items():
                if isinstance(v, list):
                    pc.setdefault(k, []).extend(v)
    return ipad, pc, read, bad


def summarize_log(lines):
    ipad, pc, read, bad = parse_log(lines)

    def col(key):
        return [d[key] for d in ipad if isinstance(d.get(key), (int, float))]

    fps, errs, avg, mx = col("decode_fps"), col("decode_errors"), col("decode_ms_avg"), col("decode_ms_max")
    size, send, hook = pc.get("bytes", []), pc.get("send_ms", []), [v for v in pc.get("hook_ms", []) if v <= HOOK_MS_MAX_VALID]
    cb = pc.get("hook_cb_us", [])
    rtt, o2p, unacked, events = pc.get("rtt_ms", []), pc.get("out2present_ms", []), pc.get("unacked", []), pc.get("events", [])
    t0, t1, t2, gap = col("ticks0"), col("ticks1"), col("ticks2p"), col("gap_max")
    ticks = sum(t0) + sum(t1) + sum(t2)
    step2, modes = col("ticks_step2"), pc.get("modes", [])
    cur50, cur95 = col("cursor_ms_p50"), col("cursor_ms_p95")
    return {
        "rtt_n": len(rtt), "rtt_ms_p50": percentile(rtt, 50), "rtt_ms_p99": percentile(rtt, 99),
        "rtt_ms_max": max(rtt) if rtt else None,
        "out2present_ms_p50": percentile(o2p, 50), "out2present_ms_p95": percentile(o2p, 95),
        "out2present_ms_p99": percentile(o2p, 99),
        "unacked_max": max(unacked) if unacked else None,
        "realigns": sum(1 for e in events if "重新对齐（第" in e),
        "keyframe_requests": sum(1 for e in events if "iPad 要完整帧：" in e),
        "one_frame_tick_ratio": round(sum(t1) / ticks, 4) if ticks else None,
        # 30 帧会话的节奏：理想是每两个刷新周期恰好一帧，分母是「周期数的一半」。
        # 日志里出现过 30 帧的模式（含回放）才算；纯 60 帧的会话里这个数没有意义，给 None。不按秒拆：混着跑的日志整段一起算
        "two_tick_ratio": (round(sum(step2) / (ticks / 2), 4)
                           if ticks and step2 and any(m.endswith(" 30 帧") for m in modes) else None),
        "mode": "、".join(dict.fromkeys(modes)) if modes else None,
        "ticks0": sum(t0), "ticks2p": sum(t2),
        "gap_max": max(gap) if gap else None, "stall_seconds": sum(1 for v in gap if v >= 3),
        "inflight_max": max(col("inflight_max"), default=None),
        # 按刷新节拍显示之后才有这两个键；旧日志里没有，给 None
        "queue_max": max(col("queue_max"), default=None),
        "late_drop": sum(col("late_drop")) if col("late_drop") else None,
        "queue_avg_median": statistics.median(col("queue_avg")) if col("queue_avg") else None,
        "phase_ms_median": statistics.median(col("phase_ms")) if col("phase_ms") else None,
        "cut_ms_median": statistics.median(col("cut_ms")) if col("cut_ms") else None,
        "cursor_ms_p50_median": statistics.median(cur50) if cur50 else None,
        "cursor_ms_p95_median": statistics.median(cur95) if cur95 else None,
        "thermal_max": max(col("thermal"), default=None),
        "events": events,
        "lines_read": read, "lines_bad": bad, "ipad_seconds": len(ipad),
        "fps_median": statistics.median(fps) if fps else None,
        "fps_min": min(fps) if fps else None,
        "fps_below_58": sum(1 for v in fps if v < 58),
        "fps_below_28": sum(1 for v in fps if v < 28),
        "decode_errors": sum(errs), "error_seconds": sum(1 for v in errs if v > 0),
        "decode_ms_avg_median": statistics.median(avg) if avg else None,
        "decode_ms_max": max(mx) if mx else None,
        "slow20_seconds": sum(1 for v in mx if v > 20), "slow33_seconds": sum(1 for v in mx if v > 33),
        "frames": len(size),
        "bytes_p50": percentile(size, 50), "bytes_p95": percentile(size, 95), "bytes_max": max(size) if size else None,
        "send_ms_p50": percentile(send, 50), "send_ms_p99": percentile(send, 99),
        "send_ms_max": max(send) if send else None,
        "hook_n": len(hook), "hook_ms_max": max(hook) if hook else None,
        "hook_ms_mean": sum(hook) / len(hook) if hook else None,
        "hook_ms_nonzero_pct": 100 * sum(1 for v in hook if v > 0) / len(hook) if hook else None,
        "hook_cb_n": len(cb), "hook_cb_us_p50": percentile(cb, 50), "hook_cb_us_p99": percentile(cb, 99),
        "hook_cb_us_max": max(cb) if cb else None,
    }


LABELS = [
    ("mode", "模式（日志里出现过的）"),
    ("lines_read", "读到的日志行数"), ("lines_bad", "格式不对被跳过的统计行"), ("ipad_seconds", "iPad 统计的秒数"),
    ("fps_median", "解码帧率中位"), ("fps_min", "解码帧率最低"), ("fps_below_58", "帧率低于 58 的秒数"),
    ("fps_below_28", "帧率低于 28 的秒数（30 帧模式看这项）"),
    ("decode_errors", "解码错误合计"), ("error_seconds", "有解码错误的秒数"),
    ("decode_ms_avg_median", "每帧解码耗时中位 ms"), ("decode_ms_max", "最长单帧解码 ms"),
    ("slow20_seconds", "含 >20 ms 慢帧的秒数"), ("slow33_seconds", "含 >33 ms 慢帧的秒数"),
    ("frames", "电脑发出的帧数"), ("bytes_p50", "每帧字节 中位"), ("bytes_p95", "每帧字节 95%"),
    ("bytes_max", "每帧字节 最大"), ("send_ms_p50", "发送耗时 ms 中位"), ("send_ms_p99", "发送耗时 ms 99%"),
    ("send_ms_max", "发送耗时 ms 最大"), ("hook_n", "钩子回调次数"), 
    ("hook_ms_max", "事件到回调入口延迟 ms 最大（分辨率约 15.6 ms）"),
    ("hook_ms_mean", "事件到回调入口延迟 ms 平均（分辨率约 15.6 ms）"),
    ("hook_ms_nonzero_pct", "hook_ms 非零样本占比 %"),
    ("hook_cb_n", "钩子回调自身耗时样本数"), ("hook_cb_us_p50", "钩子回调自身耗时 µs 中位"),
    ("hook_cb_us_p99", "钩子回调自身耗时 µs 99%"), ("hook_cb_us_max", "钩子回调自身耗时 µs 最大"),
    ("rtt_n", "心跳往返样本数"), ("rtt_ms_p50", "心跳往返 ms 中位"), ("rtt_ms_p99", "心跳往返 ms 99%"),
    ("rtt_ms_max", "心跳往返 ms 最大"),
    ("out2present_ms_p50", "编码输出→提交显示 ms 中位"), ("out2present_ms_p95", "编码输出→提交显示 ms 95%"),
    ("out2present_ms_p99", "编码输出→提交显示 ms 99%"), ("unacked_max", "未确认帧数 最大"),
    ("realigns", "重新对齐次数"), ("keyframe_requests", "iPad 要完整帧次数"),
    ("one_frame_tick_ratio", "恰好一帧新画面的刷新周期占比"),
    ("two_tick_ratio", "每两个刷新周期恰好一帧的占比（30 帧模式看这项）"), ("ticks0", "没有新帧的刷新周期数"),
    ("ticks2p", "有两帧以上新帧的刷新周期数"), ("gap_max", "连续没有新帧的最长周期数"),
    ("stall_seconds", "出现 ≥3 个周期没有新帧的秒数"), ("inflight_max", "在解码中的帧数 最大"),
    ("queue_max", "等待显示的帧数 最大"), ("late_drop", "排队超深丢掉的帧数"),
    ("queue_avg_median", "排队深度均值（各秒中位）"),
    ("phase_ms_median", "帧到达相位 ms（各秒中位）"), ("cut_ms_median", "显示分界线 cut ms（各秒中位）"),
    ("cursor_ms_p50_median", "光标带内延迟 ms 中位（各秒中位的中位）"),
    ("cursor_ms_p95_median", "光标带内延迟 ms 95%（各秒 95% 的中位）"), ("thermal_max", "发热状态 最大"),
]


def _fmt(key, v):
    if not isinstance(v, float):
        return v
    return round(v, 3 if key == "hook_ms_mean" else 2)  # 毫秒以下的平均值不能被两位小数吃掉


def format_summary(s):
    lines = [f"{label}: {_fmt(key, s.get(key))}" for key, label in LABELS]
    return "\n".join(lines + ["事件："] + [f"  {e}" for e in s.get("events", [])])
