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
    if length < 16:
        raise ConnectionError(f"usbmux 回复长度非法：{length}")
    try:
        reply = plistlib.loads(_recv_exact(sock, length - 16))
    except ValueError as e:
        raise ConnectionError(f"usbmux 回复不是合法 plist：{e}") from e
    if not isinstance(reply, dict):
        raise ConnectionError("usbmux 回复不是字典")
    return reply


def list_devices():
    with socket.create_connection(ADDR, timeout=3) as s:
        reply = _request(s, {"MessageType": "ListDevices"}, 1)
    if reply.get("MessageType") == "Result" and reply.get("Number", 0) != 0:
        raise ConnectionError(f"usbmux ListDevices 返回 {reply.get('Number')}")
    devices = reply.get("DeviceList", [])
    if not isinstance(devices, list):
        raise ConnectionError("usbmux DeviceList 格式不对")
    out = []
    for d in devices:
        if not isinstance(d, dict) or "DeviceID" not in d or not isinstance(d.get("Properties"), dict):
            continue
        props = d["Properties"]
        out.append({"id": d["DeviceID"], "udid": props.get("SerialNumber", ""),
                    "conn": props.get("ConnectionType", "")})
    return out


def connect(device_id, port):
    s = socket.create_connection(ADDR, timeout=3)
    try:
        reply = _request(s, {"MessageType": "Connect", "DeviceID": device_id, "PortNumber": socket.htons(port)}, 2)
        if reply.get("Number") != 0:
            raise ConnectionError(f"usbmux Connect 返回 {reply.get('Number')}（3 表示 iPad 上的 App 没在监听）")
        s.settimeout(None)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except BaseException:
        s.close()
        raise
    return s
