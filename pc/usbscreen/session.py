"""一次连接：发画面 + 光标，读回 iPad 统计；任一方向出错即结束。"""
import json
import socket
import threading
import time

from . import protocol
from .measure import SecondStats
from .video import VideoSource


class Session:
    RESTART_MIN_INTERVAL = 2.0  # 两次重启编码器的最小间隔（秒）

    def __init__(self, sock, log, video_cmd=None, source_factory=VideoSource):
        self.sock, self.log = sock, log
        self.video_cmd, self.source_factory = video_cmd, source_factory
        self.last_error = None  # iPad 最近一次上报的解码错误 OSStatus
        self._rlock = threading.Lock()
        self._last_restart = float("-inf")
        self._timer = None
        self.awaiting_first = True  # 当前源还没吐出首帧（其首帧必为 IDR，此时的请求无意义）
        self.restart_at = None  # 最近一次重启的时刻，视频循环见到新源首帧后清空
        self.lock = threading.Lock()  # 视频循环与光标发送线程共用一个 socket
        self.stop = threading.Event()
        self.src = None
        self._pos = None
        self._moved = threading.Event()
        self.stats = SecondStats()  # 每秒写一行「PC {...}」：每帧字节数、发送耗时、钩子回调延迟
        self._stats_at = time.monotonic()

    def on_hook_delay(self, ms):
        """在钩子线程里调用，绝不阻塞：系统产生鼠标事件到回调执行隔了多少毫秒。"""
        if ms <= 60000:  # 合成 SendInput 事件的时间戳取模后会出现约 4.29e9
            self.stats.add("hook_ms", ms)

    def on_hook_cb_us(self, us):
        """在钩子线程里调用，绝不阻塞：回调自身（不含 CallNextHookEx）用了多少微秒。"""
        self.stats.add("hook_cb_us", us)

    def send_frame(self, frame):
        t0 = time.perf_counter()
        self.send(protocol.VIDEO, frame)
        self.stats.add("bytes", len(frame))
        self.stats.add("send_ms", round((time.perf_counter() - t0) * 1000, 2))
        now = time.monotonic()
        if now - self._stats_at >= 1:
            self._stats_at = now
            self.log("PC " + json.dumps(self.stats.take()))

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

    def request_keyframe(self):
        """iPad 要完整帧：重启编码器（新进程首帧即 IDR）。2 秒内至多一次，窗口内的请求合并成到期后补一次。"""
        with self._rlock:
            if self.stop.is_set() or self.awaiting_first:
                return  # 新源首帧必是 IDR：此时的请求直接丢弃，不延后
            wait = self._last_restart + self.RESTART_MIN_INTERVAL - time.monotonic()
            if wait > 0:
                if self._timer is None:
                    self._timer = threading.Timer(wait, self._deferred_restart)
                    self._timer.daemon = True
                    self._timer.start()
                return
            self._restart_locked()

    def _deferred_restart(self):
        with self._rlock:
            self._timer = None
            if not self.stop.is_set() and not self.awaiting_first:
                self._restart_locked()

    def _restart_locked(self):
        self._last_restart = time.monotonic()
        err = f"，iPad last_error={self.last_error}" if self.last_error is not None else ""
        self.log(f"iPad 请求完整帧，重启编码器{err}")
        old = self.src
        try:
            self.restart_at = time.monotonic()
            new = self.source_factory(self.video_cmd)
        except Exception as e:
            self.log(f"重启编码器失败：{e!r}")
            self.end()
            return
        self.awaiting_first = True
        self.src = new  # 先换上新源，视频循环见到后切过去
        if self.stop.is_set():  # end() 可能在换源前已读过旧 src：这里补关，避免残留 ffmpeg
            new.close()
            return
        if old is not None:
            old.close()  # 旧源的 frames() 随之结束

    def end(self):
        """让视频循环尽快醒来：置位 stop 并杀掉 ffmpeg（幂等）。"""
        self.stop.set()
        if self._timer is not None:
            self._timer.cancel()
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
                    elif mtype == protocol.KEYFRAME:
                        self.request_keyframe()
                    elif mtype == protocol.STATS:
                        try:
                            st = json.loads(payload)
                            self.log(f"iPad {st}")
                            if isinstance(st, dict) and st.get("last_error"):
                                self.last_error = st["last_error"]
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
    s = Session(sock, log, video_cmd, source_factory)
    src = s.src = source_factory(video_cmd)
    def run_hook():
        try:
            hook(rect, s.on_move, s.stop, s.on_hook_delay, s.on_hook_cb_us)
        except Exception as e:
            log(f"鼠标钩子不可用，继续只推画面：{e!r}")

    threads = [threading.Thread(target=s.reader, daemon=True),
               threading.Thread(target=s.cursor_sender, daemon=True),
               threading.Thread(target=run_hook, daemon=True)]
    for t in threads:
        t.start()
    try:
        while True:
            first = True
            for frame in src.frames():
                if s.stop.is_set() or s.src is not src:
                    break
                if first:
                    with s._rlock:
                        if s.src is src:
                            s.awaiting_first = False
                            if s.restart_at is not None:
                                log(f"重启后首帧耗时 {(time.monotonic() - s.restart_at) * 1000:.0f} ms")
                                s.restart_at = None
                    first = False
                s.send_frame(frame)
            if s.stop.is_set() or s.src is src:
                break
            src = s.src  # 有意重启：换到新源继续，不算画面源自行结束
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
        s.end()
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
