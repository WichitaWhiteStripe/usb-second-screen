"""通过 Apple Mobile Device Service（usbmuxd 协议，127.0.0.1:27015）连到 iPad 上的端口。"""
import plistlib
import socket
import struct
import threading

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


def _read_plist(sock):
    length = struct.unpack("<IIII", _recv_exact(sock, 16))[0]
    if length < 16:
        raise ConnectionError(f"usbmux 回复长度非法：{length}")
    body = _recv_exact(sock, length - 16)
    try:
        reply = plistlib.loads(body)
    except Exception as e:  # ValueError、expat 的 ExpatError 等
        raise ConnectionError(f"usbmux 回复不是合法 plist：{e}") from e
    if not isinstance(reply, dict):
        raise ConnectionError("usbmux 回复不是字典")
    return reply


def _request(sock, msg, tag):
    sock.sendall(pack_request(msg, tag))
    return _read_plist(sock)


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


def parse_event(msg):
    """Listen 之后服务推来的一条消息 → ("attached", 设备号, 连接方式) / ("detached", 设备号, "")；别的消息返回 None。"""
    kind, dev = msg.get("MessageType"), msg.get("DeviceID")
    if not isinstance(dev, int):
        return None
    if kind == "Attached":
        props = msg.get("Properties")
        return "attached", dev, props.get("ConnectionType", "") if isinstance(props, dict) else ""
    if kind == "Detached":
        return "detached", dev, ""
    return None


def _subscribe():
    """连上服务并发 Listen；返回已订阅的 socket。被拒或出错抛 ConnectionError / OSError，socket 已关。"""
    s = socket.create_connection(ADDR, timeout=3)
    try:
        reply = _request(s, {"MessageType": "Listen"}, 3)
        if reply.get("Number") != 0:
            raise ConnectionError(f"usbmux Listen 返回 {reply.get('Number')}")
        s.settimeout(None)
    except BaseException:
        s.close()
        raise
    return s


def listen():
    """订阅设备接入和拔出：生成器，逐条产出 parse_event 的结果。

    订阅成功后服务会先把已经接着的设备各推一条 Attached。连接断开或服务拒绝时抛 ConnectionError / OSError。
    """
    s = _subscribe()
    try:
        while True:
            ev = parse_event(_read_plist(s))
            if ev is not None:
                yield ev
    finally:
        s.close()


class DeviceWatcher:
    """后台线程跟踪现在接着哪些 USB 设备。

    平时靠 Listen 订阅；订阅断了就查一次设备列表、等 POLL 秒再重新订阅，等于退回轮询。
    每次订阅成功先用设备列表打底，再套用事件，所以轮询转订阅的空档里拔掉的设备不会残留。
    start() 只调一次；stop() 后不能再 start。stop() 会关掉订阅连接让线程尽快退出，join() 等它结束。
    """

    POLL = 0.5

    def __init__(self):
        self._ids = []
        self.changed = threading.Event()  # 设备列表每变一次置位一次；使用方 wait 之后自己 clear
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._sock = None
        self._thread = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        with self._lock:
            sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)  # 唤醒正阻塞在 recv 的线程
            except OSError:
                pass
            sock.close()

    def join(self, timeout=None):
        if self._thread is not None:
            self._thread.join(timeout)

    def device(self):
        """当前接着的第一个 USB 设备号；没有返回 None。"""
        ids = self._ids
        return ids[0] if ids else None

    def _set(self, ids):
        if ids != self._ids:
            self._ids = ids
            self.changed.set()

    @staticmethod
    def _usb_ids():
        return [d["id"] for d in list_devices() if d["conn"] == "USB"]

    def _listen_once(self):
        sock = _subscribe()
        try:
            with self._lock:
                self._sock = sock
            if self._stop.is_set():
                return
            self._set(self._usb_ids())  # 先订阅再打底：订阅后的变化都在事件里，不会漏
            while not self._stop.is_set():
                ev = parse_event(_read_plist(sock))
                if ev is None:
                    continue
                kind, dev, conn = ev
                ids = list(self._ids)
                if kind == "attached" and conn == "USB" and dev not in ids:
                    ids.append(dev)
                elif kind == "detached" and dev in ids:
                    ids.remove(dev)
                self._set(ids)
        finally:
            with self._lock:
                self._sock = None
            sock.close()

    def _run(self):
        while not self._stop.is_set():
            try:
                self._listen_once()
            except Exception:
                pass
            if self._stop.is_set():
                return
            try:
                self._set(self._usb_ids())
            except Exception:
                self._set([])
            self._stop.wait(self.POLL)
