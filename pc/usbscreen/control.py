"""握手，以及控制连接：心跳请求与应答、对时、光标（只发最新位置）、把其余消息分发给会话。"""
import socket
import threading
import time

from . import protocol
from .clock import ClockSync, now_us


class HelloTimeout(ConnectionError):
    """等不到对方的握手：iPad 上是没有握手的旧版 App。"""


class OldPeer(HelloTimeout):
    """第一条消息就不是握手：旧版 App（连上就每秒发统计）。mtype 是那条消息的类型。"""

    def __init__(self, mtype):
        super().__init__(f"第一条消息不是握手，而是类型 {mtype}：对方是没有握手的旧版 App")
        self.mtype = mtype


class VersionMismatch(ConnectionError):
    def __init__(self, remote):
        super().__init__(f"协议版本不一致：电脑 {protocol.VERSION}，iPad {remote}")
        self.remote = remote


def handshake(sock, role, session_id, build, timeout=1.0, extra=None):
    """连上后先发本端握手，再等对方握手（最多 timeout 秒）。extra：并进本端握手的可选字段（如显示方式），不能盖掉固定的五个。

    返回 (对方握手的字典, MessageReader, 握手之后已经收到的消息列表)；调用方接着用这个 reader 读后面的字节。
    等不到抛 HelloTimeout；第一条消息不是握手抛 OldPeer（HelloTimeout 的子类）；握手内容解不开抛 ProtocolError；版本不一致先发「再见」再抛 VersionMismatch。
    """
    hello = {"protocol": protocol.VERSION, "role": role, "session": session_id, "build": build, "features": []}
    sock.sendall(protocol.pack_hello({**hello, **{k: v for k, v in (extra or {}).items() if k not in hello}}))
    reader, pending = protocol.MessageReader(), []
    deadline = time.monotonic() + timeout
    while not pending:
        left = deadline - time.monotonic()
        if left <= 0:
            raise HelloTimeout(f"{timeout:g} 秒内没有收到握手")
        sock.settimeout(left)
        try:
            data = sock.recv(65536)
        except socket.timeout:
            raise HelloTimeout(f"{timeout:g} 秒内没有收到握手") from None
        if not data:
            raise ConnectionError("握手前连接被关闭")
        pending = reader.feed(data)
    mtype, payload = pending[0]
    if mtype != protocol.HELLO:
        raise OldPeer(mtype)
    hello = protocol.unpack_hello(payload)
    if hello.get("protocol") != protocol.VERSION:
        try:
            sock.sendall(protocol.pack_bye(protocol.BYE_VERSION, "协议版本不一致"))
        except OSError:
            pass
        raise VersionMismatch(hello.get("protocol"))
    return hello, reader, pending[1:]


class ControlChannel:
    """控制连接。两个线程：run_reader（读）和 run_sender（光标 + 每秒心跳 + 每秒回调）。

    handlers：{消息类型: 函数(内容)}，心跳之外的消息交给它；没登记的类型跳过。
    stats：SecondStats，往里记心跳往返 rtt_ms。on_second：每秒在发送线程里调用一次。
    """

    TIMEOUT = 3.0        # 这么久没收到任何消息就判定断线（暂停期间不判）
    PING_INTERVAL = 1.0

    def __init__(self, sock, reader, pending, log, handlers, stats, on_second=lambda: None):
        self.sock, self.log, self.handlers, self.stats, self.on_second = sock, log, handlers, stats, on_second
        self._reader, self._pending = reader, pending
        self.clock = ClockSync()          # offset_us = iPad 时钟 − 电脑时钟
        self.stop = threading.Event()
        self.end_reason = None
        self._end_lock = threading.Lock()
        self.paused = False               # iPad 说了「暂停」：不发光标、不判心跳超时
        self._lock = threading.Lock()     # 只保护这条连接的发送；消息都只有几十字节
        self._pos = None                  # (x, y, visible, 钩子回调时刻)；后到覆盖先到
        self._wake = threading.Event()
        self._ping_seq = 0
        self._rtt_from = 0                # 序号小于它的心跳不计入往返统计（暂停期间发的）
        self._watch = {}                  # 心跳序号 -> 收到应答时调用一次的函数

    def send(self, message):
        with self._lock:
            self.sock.sendall(message)

    def end(self, reason):
        """结束这条连接（幂等）；第一个原因记下来。"""
        with self._end_lock:
            if self.stop.is_set():
                return
            self.end_reason = reason
            self.stop.set()
        self._wake.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)  # 唤醒阻塞在 recv 的读线程
        except OSError:
            pass
        try:
            self.sock.close()  # Windows 上只 shutdown 唤不醒 recv，要连 close 一起做
        except OSError:
            pass

    def on_move(self, x, y, visible):
        """在鼠标钩子线程里调用，绝不阻塞、绝不发送：只存最新位置。"""
        self._pos = (x, y, 1 if visible else 0, now_us())
        self._wake.set()

    def resend_cursor(self):
        """恢复之后：把当前位置再发一次。"""
        self._wake.set()

    def ping(self, on_pong=None):
        """立刻发一条心跳请求；on_pong 在收到它的应答时调用一次（读线程里）。"""
        with self._lock:
            self._ping_seq += 1
            seq = self._ping_seq
            if on_pong is not None:
                self._watch[seq] = on_pong
            self.sock.sendall(protocol.pack(protocol.PING, seq, now_us()))

    def skip_rtt_before_next_ping(self):
        """恢复后：丢弃之前的对时样本。暂停期间发的心跳要等 iPad 回来才被应答，往返和偏移都没有意义：
        从下一条起才计入统计和对时，之前序号的迟到应答不再喂给对时。"""
        with self._lock:
            self._rtt_from = self._ping_seq + 1
        self.clock.reset()

    def run_sender(self):
        next_ping = time.monotonic()
        try:
            while not self.stop.is_set():
                if self._wake.wait(max(0.0, next_ping - time.monotonic())):
                    self._wake.clear()
                    pos = self._pos
                    if pos is not None and not self.paused and not self.stop.is_set():
                        self.send(protocol.pack(protocol.CURSOR, *pos))
                if time.monotonic() >= next_ping:
                    next_ping = time.monotonic() + self.PING_INTERVAL
                    self.ping()
                    self.on_second()
        except OSError as e:
            self.end(f"控制连接发送失败：{e!r}")
        except Exception as e:  # on_second 等回调里的意外错误也要让会话结束并留下原因
            self.end(f"控制发送线程出错：{e!r}")

    def run_reader(self):
        try:
            self.sock.settimeout(self.TIMEOUT)
            for mtype, payload in self._pending:
                self._dispatch(mtype, payload)
            while not self.stop.is_set():
                try:
                    data = self.sock.recv(65536)
                except socket.timeout:
                    if self.paused:
                        continue
                    self.end(f"心跳超时：{self.TIMEOUT:g} 秒没有收到 iPad 的任何消息")
                    break
                if not data:
                    self.end("iPad 关闭了控制连接")
                    break
                for mtype, payload in self._reader.feed(data):
                    self._dispatch(mtype, payload)
        except protocol.ProtocolError as e:
            self.end(f"控制连接上的字节不符合协议：{e}")
        except OSError as e:
            self.end(f"控制连接读取中断：{e!r}")
        except Exception as e:  # 处理函数里的意外错误也要让会话结束并留下原因，不能悄悄死掉读线程
            self.end(f"处理控制消息时出错：{e!r}")

    def _dispatch(self, mtype, payload):
        try:
            if mtype == protocol.PING:
                seq, t = protocol.unpack(protocol.PING, payload)
                self.send(protocol.pack(protocol.PONG, seq, t, now_us()))
            elif mtype == protocol.PONG:  # 应答不引出任何东西
                seq, t, t_rx = protocol.unpack(protocol.PONG, payload)
                # 暂停期间到的应答不计往返、不喂对时：iPad 挂起后回来会先补回攒下的应答（「恢复」还在后面），
                # 往返里含着挂起的时长。paused 由「暂停 / 恢复」消息在这同一个读线程里改，这里读到的就是当前值
                if seq >= self._rtt_from and not self.paused:
                    rtt = self.clock.on_pong(t, t_rx, now_us())
                    if rtt is not None:
                        self.stats.add("rtt_ms", round(rtt / 1000, 2))
                        # 把往返拆成两段，看慢的是哪一程。上行 = 电脑发出 → iPad 收到（iPad 的时刻按对时偏移换回电脑时钟），
                        # 下行 = 其余（iPad 发应答、USB、电脑读线程轮到）。偏移取自最近 10 次里往返最短的那次，
                        # 那一次按两程各半算；所以单看一条不准，看的是慢的那些条偏在哪一程
                        up = t_rx - self.clock.offset_us - t
                        self.stats.add("rtt_up_ms", round(up / 1000, 2))
                        self.stats.add("rtt_down_ms", round((rtt - up) / 1000, 2))
                cb = self._watch.pop(seq, None)
                if cb is not None:
                    cb()
            elif mtype in self.handlers:
                self.handlers[mtype](payload)
        except protocol.ProtocolError as e:
            self.log(f"控制消息（类型 {mtype}）内容不合法，已忽略：{e}")
