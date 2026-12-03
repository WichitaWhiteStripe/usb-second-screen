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


_LINE = re.compile(r"^\d\d:\d\d:\d\d (iPad|PC) (\{.*\})\s*$")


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
    return {
        "lines_read": read, "lines_bad": bad, "ipad_seconds": len(ipad),
        "fps_median": statistics.median(fps) if fps else None,
        "fps_min": min(fps) if fps else None,
        "fps_below_58": sum(1 for v in fps if v < 58),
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
    ("lines_read", "读到的日志行数"), ("lines_bad", "格式不对被跳过的统计行"), ("ipad_seconds", "iPad 统计的秒数"),
    ("fps_median", "解码帧率中位"), ("fps_min", "解码帧率最低"), ("fps_below_58", "帧率低于 58 的秒数"),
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
]


def _fmt(key, v):
    if not isinstance(v, float):
        return v
    return round(v, 3 if key == "hook_ms_mean" else 2)  # 毫秒以下的平均值不能被两位小数吃掉


def format_summary(s):
    return "\n".join(f"{label}: {_fmt(key, s.get(key))}" for key, label in LABELS)
