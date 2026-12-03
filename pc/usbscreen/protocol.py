"""消息格式：类型 u8 + 长度 u32 大端 + 内容。"""
import struct

CURSOR, PING, VIDEO, STATS, KEYFRAME = 1, 2, 4, 5, 9
_HEADER = struct.Struct(">BI")


def encode(mtype, payload=b""):
    return _HEADER.pack(mtype, len(payload)) + payload


def cursor_payload(x, y, visible):
    return struct.pack(">ffB", x, y, 1 if visible else 0)


class MessageReader:
    """喂入任意切分的字节流，吐出完整消息 (类型, 内容)。"""

    def __init__(self):
        self._buf = bytearray()

    def feed(self, data):
        self._buf += data
        out = []
        while len(self._buf) >= _HEADER.size:
            mtype, length = _HEADER.unpack_from(self._buf)
            end = _HEADER.size + length
            if len(self._buf) < end:
                break
            out.append((mtype, bytes(self._buf[_HEADER.size:end])))
            del self._buf[:end]
        return out
