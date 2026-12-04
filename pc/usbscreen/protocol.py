"""协议第 2 版。每条消息：类型 u8 + 长度 u32 大端 + 内容。

多字节整数一律大端；时刻是「本端单调时钟的微秒数」u64。不认识的消息类型由调用方跳过。
"""
import json
import struct

VERSION = 2
MAX_LEN = 4 * 1024 * 1024  # 单条消息内容的长度上限，超过即断开该连接

CURSOR, PING, PONG, VIDEO, STATS = 1, 2, 3, 4, 5
HELLO, KEYFRAME, PAUSE, RESUME, ACK = 8, 9, 10, 11, 12
MEASURE, MEASURE_RESULT, BYE, CONFIG = 13, 14, 15, 16

ROLE_CONTROL, ROLE_VIDEO = "control", "video"
KF_DECODE_ERROR, KF_SESSION_REBUILT, KF_NO_FRAMES = 1, 2, 3       # 「要完整帧」的原因
PAUSE_BACKGROUND, PAUSE_LOCK, PAUSE_OTHER = 1, 2, 3               # 「暂停」的原因
BYE_VERSION, BYE_REPLACED, BYE_BAD_SESSION, BYE_QUIT = 1, 2, 3, 4  # 「再见」的原因
MEASURE_OFF, MEASURE_LUMA, MEASURE_READBACK = 0, 1, 2
READBACK_NV12_VIDEO, READBACK_NV12_FULL = 1, 2  # 回传像素的格式：NV12，有限范围 / 全范围
READBACK_MAX_PIXELS = 1 << 18                   # 一次回传的矩形最多这么多像素（NV12 约 393 KB）
HELLO_MAX_LEN, HELLO_MAX_DEPTH = 65536, 16      # 握手内容的长度和嵌套上限，与 iPad 端 Wire.helloShapeOK 一致
FLAG_IDR = 1  # 画面帧 flags 的位 0：完整帧
# 电脑在控制连接的握手里可以带两个可选字段，告诉 iPad 这次会话怎么显示（规格 8.2；对比实验用，不带就用 iPad 自己的默认）：
#   display  显示路径：immediate 解完马上交给系统图层；layer 按刷新节拍交给系统图层；timed 同上但帧带显示时刻；
#            contents 按节拍把解码结果直接设成图层内容；metal 按节拍自己用 Metal 画
#   queue    按节拍显示时等着显示的帧最多排几帧：1 是只留最新，2 是多垫一帧吸收抖动
# iPad 不认识的取值按它的默认处理；实际用的是哪种，看它每秒统计里的 display 键（如 "layer/2"）
DISPLAYS = ("immediate", "layer", "timed", "contents", "metal")
QUEUES = (1, 2)

_HEADER = struct.Struct(">BI")
_FIXED = {
    CURSOR: struct.Struct(">ffBQ"),    # x, y, visible, t（钩子回调时刻）
    PING: struct.Struct(">IQ"),        # seq, t（发送时刻）
    PONG: struct.Struct(">IQQ"),       # seq, t（原样带回）, t_rx（应答方收到请求的时刻）
    KEYFRAME: struct.Struct(">BiH"),   # reason, code, epoch
    PAUSE: struct.Struct(">B"),        # reason
    ACK: struct.Struct(">HIQQQ"),      # epoch, seq, t_recv, t_decoded, t_present
}
_LUMA = struct.Struct(">BHIBQQQ")      # mode=1, epoch, seq, luma, t_recv, t_decoded, t_present
_BLOCK = struct.Struct(">BHIBHHHH")    # mode=2, epoch, seq, 像素格式, x, y, w, h；其后是像素
_CONFIG = struct.Struct(">HHHBBB")     # epoch, width, height, fps, matrix, full_range
_FRAME = struct.Struct(">HIBQH")       # epoch, seq, flags, t_out, damage_len
_RECT = struct.Struct(">HHHH")
_U16 = struct.Struct(">H")
_U32 = struct.Struct(">I")


class ProtocolError(ConnectionError):
    """对端发来的字节不符合协议。"""


def encode(mtype, payload=b""):
    return _HEADER.pack(mtype, len(payload)) + payload


def pack(mtype, *fields):
    """定长消息（CURSOR、PING、PONG、KEYFRAME、PAUSE、ACK）→ 完整的一条消息。"""
    return encode(mtype, _FIXED[mtype].pack(*fields))


def unpack(mtype, payload):
    """定长消息的内容 → 字段元组。内容比格式长时忽略多出的部分（以后加可选字段）。"""
    s = _FIXED[mtype]
    if len(payload) < s.size:
        raise ProtocolError(f"消息 {mtype} 太短：{len(payload)} < {s.size}")
    return s.unpack_from(payload)


def pack_hello(fields):
    return encode(HELLO, json.dumps(fields, separators=(",", ":")).encode())


def _reject_constant(name):
    raise ProtocolError(f"握手里有不允许的数值 {name}")


def _hello_shape_ok(payload):
    """交给 JSON 解析器之前的预检：不超长、字符串之外的 [ { 嵌套不超过上限、不含 0x00。规则与 iPad 端相同。"""
    if len(payload) > HELLO_MAX_LEN or b"\x00" in payload:
        return False
    depth, in_string, escaped = 0, False, False
    for b in payload:
        if in_string:
            if escaped:
                escaped = False
            elif b == 0x5C:
                escaped = True
            elif b == 0x22:
                in_string = False
        elif b == 0x22:
            in_string = True
        elif b in (0x5B, 0x7B):
            depth += 1
            if depth > HELLO_MAX_DEPTH:
                return False
        elif b in (0x5D, 0x7D):
            depth -= 1
    return True


def unpack_hello(payload):
    if not _hello_shape_ok(payload):
        raise ProtocolError("握手内容超长、嵌套过深或含 0x00")
    try:
        d = json.loads(payload.decode("utf-8"), parse_constant=_reject_constant)
    except (ValueError, RecursionError) as e:
        raise ProtocolError(f"握手不是合法 JSON：{e}") from e
    if not isinstance(d, dict):
        raise ProtocolError("握手不是 JSON 对象")
    return d


def pack_bye(reason, text=""):
    return encode(BYE, bytes([reason]) + text.encode())


def unpack_bye(payload):
    if not payload:
        raise ProtocolError("再见消息为空")
    return payload[0], payload[1:].decode("utf-8", "replace")


def pack_measure(mode, rect=None):
    return encode(MEASURE, bytes([mode]) + (_RECT.pack(*rect) if rect else b""))


def unpack_measure(payload):
    if not payload:
        raise ProtocolError("测量指令为空")
    if len(payload) == 1:
        return payload[0], None
    if len(payload) < 1 + _RECT.size:
        raise ProtocolError("测量指令的矩形被截断")
    return payload[0], _RECT.unpack_from(payload, 1)


def pack_luma(epoch, seq, luma, t_recv, t_decoded, t_present):
    return encode(MEASURE_RESULT, _LUMA.pack(MEASURE_LUMA, epoch, seq, luma, t_recv, t_decoded, t_present))


def unpack_luma(payload):
    """亮度探测结果 → (epoch, seq, luma, t_recv, t_decoded, t_present)；不是亮度探测返回 None；空内容抛 ProtocolError。"""
    if not payload:
        raise ProtocolError("测量结果为空")
    if payload[0] != MEASURE_LUMA:
        return None
    if len(payload) < _LUMA.size:
        raise ProtocolError("亮度探测结果太短")
    return _LUMA.unpack_from(payload)[1:]


def pack_readback(epoch, seq, fmt, x, y, w, h, pixels):
    return encode(MEASURE_RESULT, _BLOCK.pack(MEASURE_READBACK, epoch, seq, fmt, x, y, w, h) + pixels)


def unpack_readback(payload):
    """回传的一块 → (epoch, seq, 像素格式, x, y, w, h, 像素)；不是回传返回 None。

    像素是 NV12：先 w×h 字节亮度，再 w×h/2 字节色度（Cb Cr 交替）。宽高必须是正偶数、不超过 READBACK_MAX_PIXELS，
    像素字节数必须正好是 w×h×3/2，像素格式必须认识；x、y 必须是偶数（NV12 色度按 2×2 对齐）；否则抛 ProtocolError。
    """
    if not payload:
        raise ProtocolError("测量结果为空")
    if payload[0] != MEASURE_READBACK:
        return None
    if len(payload) < _BLOCK.size:
        raise ProtocolError("回传的块头被截断")
    _, epoch, seq, fmt, x, y, w, h = _BLOCK.unpack_from(payload)
    pixels = payload[_BLOCK.size:]
    if fmt not in (READBACK_NV12_VIDEO, READBACK_NV12_FULL):
        raise ProtocolError(f"回传的像素格式 {fmt} 不认识")
    if x % 2 or y % 2:
        raise ProtocolError(f"回传的起点 ({x}, {y}) 不是偶数")
    if w == 0 or h == 0 or w % 2 or h % 2 or w * h > READBACK_MAX_PIXELS or len(pixels) != w * h * 3 // 2:
        raise ProtocolError(f"回传的块大小不对：{w}x{h}，像素 {len(pixels)} 字节")
    return epoch, seq, fmt, x, y, w, h, pixels


def pack_config(epoch, width, height, fps, matrix, full_range, sps, pps):
    return encode(CONFIG, _CONFIG.pack(epoch, width, height, fps, matrix, full_range)
                  + _U16.pack(len(sps)) + sps + _U16.pack(len(pps)) + pps)


def unpack_config(payload):
    """→ (epoch, width, height, fps, matrix, full_range, sps, pps)"""
    try:
        head = _CONFIG.unpack_from(payload)
        o = _CONFIG.size
        (n,) = _U16.unpack_from(payload, o)
        sps = payload[o + 2:o + 2 + n]
        o += 2 + n
        (m,) = _U16.unpack_from(payload, o)
        pps = payload[o + 2:o + 2 + m]
    except struct.error as e:
        raise ProtocolError(f"画面配置太短：{e}") from e
    if len(sps) != n or len(pps) != m:
        raise ProtocolError("画面配置里的参数集被截断")
    return head + (sps, pps)


def pack_frame(epoch, seq, flags, t_out, nals, damage=b""):
    """nals 是不带起始码的 NAL 列表；发出去时每个前面加 4 字节长度。"""
    parts = [_FRAME.pack(epoch, seq, flags, t_out, len(damage)), damage]
    for nal in nals:
        parts.append(_U32.pack(len(nal)))
        parts.append(nal)
    return encode(VIDEO, b"".join(parts))


def unpack_frame(payload):
    """→ (epoch, seq, flags, t_out, damage, NAL 列表)"""
    try:
        epoch, seq, flags, t_out, dlen = _FRAME.unpack_from(payload)
    except struct.error as e:
        raise ProtocolError(f"画面帧太短：{e}") from e
    o = _FRAME.size + dlen
    if o > len(payload):
        raise ProtocolError("画面帧的损坏区域被截断")
    damage, nals = payload[_FRAME.size:o], []
    while o < len(payload):
        if o + 4 > len(payload):
            raise ProtocolError("画面帧里的 NAL 长度被截断")
        (n,) = _U32.unpack_from(payload, o)
        if o + 4 + n > len(payload):
            raise ProtocolError("画面帧里的 NAL 被截断")
        nals.append(payload[o + 4:o + 4 + n])
        o += 4 + n
    return epoch, seq, flags, t_out, damage, nals


class MessageReader:
    """喂入任意切分的字节流，吐出完整消息 (类型, 内容)。长度超过 MAX_LEN 抛 ProtocolError。"""

    def __init__(self):
        self._buf = bytearray()

    def feed(self, data):
        self._buf += data
        buf, out, pos = self._buf, [], 0
        while len(buf) - pos >= _HEADER.size:
            mtype, length = _HEADER.unpack_from(buf, pos)
            if length > MAX_LEN:
                raise ProtocolError(f"消息 {mtype} 长度 {length} 超过上限 {MAX_LEN}")
            end = pos + _HEADER.size + length
            if len(buf) < end:
                break
            out.append((mtype, bytes(buf[pos + _HEADER.size:end])))
            pos = end
        if pos:
            del buf[:pos]  # 一次 feed 只挪一次内存
        return out
