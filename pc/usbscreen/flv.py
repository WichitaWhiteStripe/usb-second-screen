"""把 ffmpeg 输出的 FLV 字节流增量拆成「一帧一块」，交出去的仍是 Annex-B（和 annexb.AccessUnitSplitter 同一个接口）。

为什么要 FLV：裸 Annex-B 没有长度，一帧收没收完要等下一帧的开头出现才知道，每帧白等一个帧间隔；
FLV 每个 tag 开头就写着长度，读够就交。

只认本程序用得到的那一种：H.264（AVC）视频 tag。
  文件头 9 字节（"FLV"、版本、标志、头长 u32）+ 4 字节 PreviousTagSize；
  之后每个 tag：类型 u8（9 是视频，18 是脚本数据，8 是音频）、内容长度 u24、时间戳 u24 + 高 8 位、流号 u24，
  接着是内容，再接 4 字节 PreviousTagSize。
  视频 tag 的内容：第 1 字节低 4 位是编码（7 = AVC）；第 2 字节 0 = 参数集（AVCDecoderConfigurationRecord）、
  1 = 一帧的 NAL（每个前面带长度）、2 = 序列结束；再 3 字节合成时间偏移；其后是数据。
"""

_START = b"\x00\x00\x00\x01"
_TAG_HEADER = 11
_VIDEO, _AVC = 9, 7
MAX_TAG = 4 * 1024 * 1024  # 单个 tag 的内容上限，和协议的单条消息上限相同；超过就当流坏了（25 Mbps 下一帧不到 1 MB）


class FlvError(ValueError):
    """字节流不是本程序认得的 FLV。"""


def parse_avcc(rec):
    """AVCDecoderConfigurationRecord → (NAL 长度占几个字节, [SPS…], [PPS…])。"""
    if len(rec) < 7 or rec[0] != 1:
        raise FlvError("参数集记录的版本不是 1")
    size_len = (rec[4] & 3) + 1
    pos, sets = 5, []
    for mask in (0x1F, 0xFF):  # 先 SPS（个数只占低 5 位），再 PPS
        if pos >= len(rec):
            raise FlvError("参数集记录不完整")
        count, pos, group = rec[pos] & mask, pos + 1, []
        for _ in range(count):
            n = int.from_bytes(rec[pos:pos + 2], "big") if pos + 2 <= len(rec) else 0
            if n == 0 or pos + 2 + n > len(rec):
                raise FlvError("参数集记录不完整")
            group.append(bytes(rec[pos + 2:pos + 2 + n]))
            pos += 2 + n
        sets.append(group)
    return size_len, sets[0], sets[1]


class FlvSplitter:
    """feed(字节) → 这次收齐的帧（Annex-B，每个 NAL 前 4 字节起始码）列表。

    参数集 tag 不单独交出：存下来，拼在它后面第一帧的前面（等同裸码流时 dump_extra 的效果，
    下游照旧从每个世代的第一帧里取 SPS、PPS）。一帧的内容读够就交，不等它后面那 4 字节，更不等下一帧。
    流不对抛 FlvError。
    """

    def __init__(self):
        self._buf = bytearray()
        self._started = False   # 文件头读过了
        self._skip = 0          # 还要丢掉多少字节（文件头剩余部分、上一个 tag 后面的 PreviousTagSize）
        self._size_len = 4
        self._extra = b""       # 等着拼到下一帧前面的参数集（Annex-B）

    def feed(self, data):
        self._buf += data
        buf, out = self._buf, []
        while True:
            if self._skip:
                n = min(self._skip, len(buf))
                del buf[:n]
                self._skip -= n
                if self._skip:
                    break
            if not self._started:
                if len(buf) < 9:
                    break
                if buf[:3] != b"FLV":
                    raise FlvError("开头不是 FLV")
                self._started = True
                self._skip = int.from_bytes(buf[5:9], "big") + 4
                continue
            if len(buf) < _TAG_HEADER:
                break
            size = int.from_bytes(buf[1:4], "big")
            if size > MAX_TAG:
                raise FlvError(f"tag 内容 {size} 字节，超过上限")
            if len(buf) < _TAG_HEADER + size:
                break
            if buf[0] & 0x1F == _VIDEO:
                au = self._video(bytes(buf[_TAG_HEADER:_TAG_HEADER + size]))
                if au:
                    out.append(au)
            del buf[:_TAG_HEADER + size]
            self._skip = 4
        return out

    def _video(self, body):
        if len(body) < 5:
            raise FlvError("视频 tag 太短")
        if body[0] & 0x0F != _AVC:
            raise FlvError(f"视频 tag 的编码是 {body[0] & 0x0F}，不是 H.264")
        kind, data = body[1], body[5:]
        if kind == 0:
            self._size_len, sps, pps = parse_avcc(data)
            self._extra = b"".join(_START + n for n in sps + pps)
            return None
        if kind != 1:
            return None  # 序列结束
        parts, pos, n = [self._extra], 0, self._size_len
        while pos < len(data):
            size = int.from_bytes(data[pos:pos + n], "big") if pos + n <= len(data) else 0
            pos += n
            if size == 0 or pos + size > len(data):
                raise FlvError("NAL 长度不对")
            parts += [_START, data[pos:pos + size]]
            pos += size
        if len(parts) == 1:
            return None  # 没有任何 NAL 的 tag：不交，参数集留给下一帧
        self._extra = b""
        return b"".join(parts)

    def flush(self):
        """流结束。没收完的 tag 不是完整的一帧，丢掉。"""
        self._buf = bytearray()
        return []
