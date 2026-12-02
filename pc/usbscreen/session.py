"""一次连接：发画面 + 光标，读回 iPad 统计；任一方向出错即结束。"""
import json
import socket
import threading
import time

from . import protocol
from .video import VideoSource


class Session:
    def __init__(self, sock, log):
        self.sock, self.log = sock, log
        self.lock = threading.Lock()  # 视频循环与光标发送线程共用一个 socket
        self.stop = threading.Event()
        self.src = None
        self._pos = None
        self._moved = threading.Event()

    def send(self, mtype, payload=b""):
        with self.lock:
            self.sock.sendall(protocol.encode(mtype, payload))

    def on_move(self, x, y, visible):
        """在钩子线程里调用，绝不阻塞：只存最新位置（后到覆盖先到）。"""
        self._pos = (x, y, visible)
        self._moved.set()

    def cursor_sender(self):
        try:
            while not self.stop.is_set():
                if not self._moved.wait(0.2):
                    continue
                self._moved.clear()
                pos = self._pos
                if pos is not None:
                    self.send(protocol.CURSOR, protocol.cursor_payload(*pos))
        except OSError:
            self.stop.set()

    def end(self):
        """让视频循环尽快醒来：置位 stop 并杀掉 ffmpeg（幂等）。"""
        self.stop.set()
        if self.src is not None:
            self.src.close()

    def reader(self):
        r = protocol.MessageReader()
        try:
            while not self.stop.is_set():
                data = self.sock.recv(65536)
                if not data:
                    self.log("iPad 已断开")
                    break
                for mtype, payload in r.feed(data):
                    if mtype == protocol.PING:
                        self.send(protocol.PING, payload)
                    elif mtype == protocol.STATS:
                        try:
                            self.log(f"iPad {json.loads(payload)}")
                        except ValueError:
                            self.log(f"STATS 不是合法 JSON，已忽略：{payload[:80]!r}")
        except OSError as e:
            if not self.stop.is_set():
                self.log(f"读取中断：{e!r}")
        self.end()


def run_once(sock, video_cmd, rect, log, *, hook=None, source_factory=VideoSource):
    if hook is None:
        from . import cursor  # 延迟导入：cursor 在导入时要用 ctypes.windll，非 Windows 上会失败
        hook = cursor.run_hook
    s = Session(sock, log)
    src = s.src = source_factory(video_cmd)
    def run_hook():
        try:
            hook(rect, s.on_move, s.stop)
        except Exception as e:
            log(f"鼠标钩子不可用，继续只推画面：{e!r}")

    threads = [threading.Thread(target=s.reader, daemon=True),
               threading.Thread(target=s.cursor_sender, daemon=True),
               threading.Thread(target=run_hook, daemon=True)]
    for t in threads:
        t.start()
    try:
        for frame in src.frames():
            if s.stop.is_set():
                break
            s.send(protocol.VIDEO, frame)
        if not s.stop.is_set():
            # 画面源自己结束了（ffmpeg 退出），对端还好好的：属异常
            for _ in range(20):  # 管道 EOF 后进程码/stderr 可能稍晚才就绪
                if src.returncode is not None:
                    break
                time.sleep(0.05)
            time.sleep(0.1)
            log(f"画面源自行结束：returncode={src.returncode}\n{src.stderr_tail()}")
    except OSError as e:
        log(f"发送中断：{e}")
    finally:
        s.stop.set()
        src.close()
        try:
            sock.shutdown(socket.SHUT_RDWR)  # 唤醒阻塞在 recv 的 reader
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass
        for t in threads:
            t.join(1)
