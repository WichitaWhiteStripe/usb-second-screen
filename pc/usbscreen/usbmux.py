"""通过 Apple Mobile Device Service（usbmuxd 协议，127.0.0.1:27015）连到 iPad 上的端口。"""
import plistlib
import socket
import struct

ADDR = ("127.0.0.1", 27015)
_BASE = {"ClientVersionString": "usb-second-screen", "ProgName": "usb-second-screen"}


def pack_request(msg, tag):
    body = plistlib.dumps({**_BASE, **msg})
    return struct.pack("<IIII", 16 + len(body), 1, 8, tag) + body


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("usbmux 连接被关闭")
        buf += chunk
    return buf


def _request(sock, msg, tag):
    sock.sendall(pack_request(msg, tag))
    length = struct.unpack("<IIII", _recv_exact(sock, 16))[0]
    return plistlib.loads(_recv_exact(sock, length - 16))


def list_devices():
    with socket.create_connection(ADDR, timeout=3) as s:
        reply = _request(s, {"MessageType": "ListDevices"}, 1)
    return [{"id": d["DeviceID"], "udid": d["Properties"].get("SerialNumber", ""),
             "conn": d["Properties"].get("ConnectionType", "")} for d in reply.get("DeviceList", [])]


def connect(device_id, port):
    s = socket.create_connection(ADDR, timeout=3)
    reply = _request(s, {"MessageType": "Connect", "DeviceID": device_id, "PortNumber": socket.htons(port)}, 2)
    if reply.get("Number") != 0:
        s.close()
        raise ConnectionError(f"usbmux Connect 返回 {reply.get('Number')}（3 表示 iPad 上的 App 没在监听）")
    s.settimeout(None)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    return s
