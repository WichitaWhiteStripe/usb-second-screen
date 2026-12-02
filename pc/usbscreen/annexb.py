"""把 ffmpeg 输出的 Annex-B 字节流增量切成「一帧一块」。

帧边界：SPS(7)/AUD(9) 开头，或 first_mb_in_slice==0 的片(1/5)开头，且当前块里已经有片。
"""


def _find_start_codes(buf):
    """返回 [(起始码位置, 起始码长度)]。"""
    res, i, n = [], 0, len(buf)
    while i + 3 <= n:
        if buf[i] == 0 and buf[i + 1] == 0:
            if buf[i + 2] == 1:
                res.append((i, 3)); i += 3; continue
            if i + 4 <= n and buf[i + 2] == 0 and buf[i + 3] == 1:
                res.append((i, 4)); i += 4; continue
        i += 1
    return res


class AccessUnitSplitter:
    def __init__(self):
        self._buf = bytearray()  # 只保留最后一个还没收完的 NAL，所以每次从头扫也很便宜
        self._nals = []         # 已切出、尚未成帧的 NAL（含起始码）
        self._has_slice = False

    def _take_nal(self, nal):
        h = 4 if nal[2] == 0 else 3
        t = nal[h] & 0x1F
        first_slice = t in (1, 5) and len(nal) > h + 1 and nal[h + 1] & 0x80
        out = []
        if (t in (7, 9) or first_slice) and self._has_slice:
            out.append(b"".join(self._nals))
            self._nals, self._has_slice = [], False
        self._nals.append(bytes(nal))
        self._has_slice = self._has_slice or t in (1, 5)
        return out

    def feed(self, data):
        self._buf += data
        codes = _find_start_codes(self._buf)
        out = []
        # 最后一个起始码之后的 NAL 可能还没收完，留着
        cut = 0
        for (a, _), (b, _) in zip(codes, codes[1:]):
            out += self._take_nal(self._buf[a:b])
            cut = b
        if cut:
            del self._buf[:cut]
        return out

    def flush(self):
        out = []
        if self._buf:
            out += self._take_nal(self._buf)
            self._buf = bytearray()
        if self._nals:
            out.append(b"".join(self._nals))
            self._nals, self._has_slice = [], False
        return out
