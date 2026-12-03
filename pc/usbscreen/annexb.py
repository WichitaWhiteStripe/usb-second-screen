"""把 ffmpeg 输出的 Annex-B 字节流增量切成「一帧一块」。

帧边界：SPS(7)/AUD(9) 开头，或 first_mb_in_slice==0 的片(1/5)开头，且当前块里已经有片。
"""


def _find_start_codes(buf, start=0):
    """返回 [(起始码位置, 起始码长度)]，从 start 开始找；用 bytearray.find 走 C 速度。"""
    res, n = [], len(buf)
    i = max(start, 0)
    while True:
        p = buf.find(b"\x00\x00\x01", i)
        if p < 0:
            return res
        if p > 0 and buf[p - 1] == 0:  # 前面还有一个 00：四字节起始码
            res.append((p - 1, 4))
        else:
            res.append((p, 3))
        i = p + 3


def nal_units(au):
    """把一帧（含起始码）拆成不带起始码的 NAL 列表；空 NAL 丢弃。"""
    codes = _find_start_codes(au)
    ends = [a for a, _ in codes[1:]] + [len(au)]
    nals = (bytes(au[a + n:end]).rstrip(b"\x00") for (a, n), end in zip(codes, ends))  # 去掉 trailing_zero_8bits
    return [nal for nal in nals if nal]


def _nal_info(nal):
    """返回 (类型, 是否新帧开头)。头字节缺失返回 None；片的 first_mb 字节还没到时新帧标记为 None。"""
    if len(nal) < 3:
        return None
    h = 4 if nal[2] == 0 else 3
    if len(nal) <= h:
        return None
    t = nal[h] & 0x1F
    if t in (7, 9):
        return t, True
    if t in (1, 5):
        if len(nal) <= h + 1:
            return t, None
        return t, bool(nal[h + 1] & 0x80)
    return t, False


class AccessUnitSplitter:
    def __init__(self):
        self._buf = bytearray()  # 只保留最后一个还没收完的 NAL
        self._codes = []        # _buf 里已找到的起始码 [(位置, 长度)]
        self._scan = 0          # _buf 已扫描到的位置，只扫新来的字节
        self._nals = []         # 已切出、尚未成帧的 NAL（含起始码）
        self._has_slice = False

    def _take_nal(self, nal):
        info = _nal_info(nal)
        if info is None:  # 起始码后面没有字节（空 NAL 或截断），丢弃
            return []
        t, new_au = info
        out = []
        if new_au and self._has_slice:
            out.append(b"".join(self._nals))
            self._nals, self._has_slice = [], False
        self._nals.append(bytes(nal))
        self._has_slice = self._has_slice or t in (1, 5)
        return out

    def feed(self, data):
        self._buf += data
        buf, codes = self._buf, self._codes
        # 回退 3 字节，找跨两次 feed 的起始码；不早于上个起始码之后，避免重复
        floor = codes[-1][0] + codes[-1][1] if codes else 0
        start = max(self._scan - 3, floor)
        # 起始码前一个字节的 00 判四字节；start 之前的字节也要能看到，所以单独处理
        for p in _find_start_codes(buf, start):
            codes.append(p)
        self._scan = len(buf)
        out = []
        # 最后一个起始码之后的 NAL 可能还没收完，留着
        cut = 0
        for (a, _), (b, _) in zip(codes, codes[1:]):
            out += self._take_nal(buf[a:b])
            cut = b
        if cut:
            del buf[:cut]
            self._scan -= cut
            codes[:] = [(a - cut, n) for a, n in codes[-1:]]
        # 尾部那条还没收完的 NAL 已能看出是新帧开头：不等它收完，先把上一帧吐出来
        # 它留在 _buf 里，收完后照常走 _take_nal，不会重复计入
        if codes and self._has_slice:
            a = codes[-1][0]
            info = _nal_info(buf[a:a + 8])
            if info and info[1]:
                out.append(b"".join(self._nals))
                self._nals, self._has_slice = [], False
        return out

    def flush(self):
        out = []
        # 尾部连续两个以上零字节是截断的起始码（00 00 / 00 00 00），去掉；不以起始码开头的残渣丢弃
        tail = bytes(self._buf)
        if tail.endswith(b"\x00\x00"):
            tail = tail.rstrip(b"\x00")
        codes = _find_start_codes(tail)
        if codes and codes[0][0] == 0:
            out += self._take_nal(tail)
        self._buf = bytearray()
        self._codes, self._scan = [], 0
        if self._nals:
            out.append(b"".join(self._nals))
            self._nals, self._has_slice = [], False
        return out
