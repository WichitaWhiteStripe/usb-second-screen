"""一次会话：一条控制连接 + 一条画面连接（每个世代重开一条）。

画面永远不排队：电脑按「未确认帧数」判断积压，积压就整条丢弃重来（重新对齐）；
iPad 进后台先说「暂停」，电脑立刻停画面、保持控制连接，等「恢复」再开。
"""
import json
import queue
import secrets
import select
import socket
import threading
import time

from . import control, protocol, video
from .backpressure import Backpressure, FpsPolicy, Throttle
from .clock import now_us
from .measure import SecondStats

PAUSE, REALIGN, REFRESH = "pause", "realign", "refresh"  # 结束一个世代的三类原因


class Session:
    SNDBUF = 128 * 1024  # 画面连接的系统发送缓冲设小，积压留在本进程里看得见

    def __init__(self, ctl, open_conn, video_cmd, log, *, session_id, build="dev",
                 source_factory=video.VideoSource, size=(1600, 1200), tap=None, probe=None,
                 fps_top=60, adaptive_fps=True, color=(0, 0)):
        self.ctl, self.open_conn, self.video_cmd, self.log = ctl, open_conn, video_cmd, log
        self.session_id, self.build, self.source_factory, self.size = session_id, build, source_factory, size
        self.tap = tap if tap is not None else video.StreamTap(None)
        self.probe = probe
        self.stats = ctl.stats
        self.bp, self.fps = Backpressure(), FpsPolicy(fps_top, adaptive_fps)
        self.color = color              # 画面配置消息里的 (色彩矩阵, 范围)
        self._hot_note = Throttle(60)   # 已经是最低帧率还发热：每分钟最多提一次
        self.epoch = 0
        self.realigns = 0
        self.paused = False
        self._lock = threading.Lock()   # 保护 epoch、_cut、_src、_vsock、bp、fps（FpsPolicy 被三个线程用，自己不加锁）
        self._cut = None                # 当前世代被叫停的原因 (类别, 说明)；None 表示还在跑
        self._src = self._vsock = None
        self._blocked = False           # 发送线程正卡在写不进去的画面连接上
        self._resume = threading.Event()
        self._t_out = {}                # seq -> 从 ffmpeg 读完这帧的时刻，算「编码输出到提交显示」用
        self._mark = None               # (标签, 起点时刻)：等第一帧显示，量「恢复/连接到出画面」
        self._backlog = False
        ctl.handlers.update({protocol.PAUSE: self.on_pause, protocol.RESUME: self.on_resume,
                             protocol.KEYFRAME: self.on_keyframe, protocol.ACK: self.on_ack,
                             protocol.STATS: self.on_stats, protocol.MEASURE_RESULT: self.on_measure_result,
                             protocol.BYE: self.on_bye})
        ctl.on_second = self.on_second

    # ---- 起点计时：从「连接 / 恢复」到光标被确认、到第一帧显示 ----
    def mark(self, label):
        t0 = now_us()
        self._mark = (label, t0)
        self.ctl.resend_cursor()
        self.ctl.ping(on_pong=lambda: self.log(f"{label}：光标确认 {(now_us() - t0) / 1000:.0f} ms"))

    # ---- 控制连接上的消息（都在控制读线程里，不做耗时操作）----
    def on_pause(self, payload):
        (reason,) = protocol.unpack(protocol.PAUSE, payload)
        self.paused = self.ctl.paused = True
        self._resume.clear()
        self.log(f"iPad 暂停（原因 {reason}）：停画面，保持控制连接")
        self.cut(PAUSE, "iPad 暂停")

    def on_resume(self, payload):
        if not self.paused:
            return
        self.paused = self.ctl.paused = False
        self.ctl.skip_rtt_before_next_ping()
        self.log("iPad 恢复")
        self.mark("恢复")
        self._resume.set()

    def on_keyframe(self, payload):
        reason, code, epoch = protocol.unpack(protocol.KEYFRAME, payload)
        with self._lock:
            current, sent, acked, cut = self.epoch, self.bp.sent, self.bp.acked, self._cut
        if epoch != current:
            self.log(f"忽略过期的完整帧请求：世代 {epoch}，当前 {current}")
            return
        if cut is not None:  # 这个世代已经被叫停：iPad 连着要几次也只重来一次、只存一份码流
            self.log(f"忽略重复的完整帧请求：世代 {epoch} 已在重启")
            return
        self.log(f"iPad 要完整帧：reason={reason} code={code} 世代={epoch} 已发到 seq={sent} 已确认到 seq={acked}")
        if reason == protocol.KF_DECODE_ERROR:
            path = self.tap.dump(f"e{epoch}-s{acked + 1}-c{code}")
            if path:
                self.log(f"出错前的码流已存到 {path}")
        self.cut(REALIGN, f"iPad 要完整帧（reason={reason} code={code}）", epoch)

    def on_ack(self, payload):
        epoch, seq, t_recv, t_decoded, t_present = protocol.unpack(protocol.ACK, payload)
        now = now_us()
        with self._lock:
            if epoch != self.epoch:
                return
            self.bp.on_ack(seq, now)
            self.stats.add("unacked", self.bp.unacked)
            if self.bp.unacked > Backpressure.UNACKED_LIMIT:
                self._backlog = True
        t_out, local = self._t_out.get(seq), self.ctl.clock.to_local(t_present)
        if t_present and t_out is not None and local is not None:
            self.stats.add("out2present_ms", round((local - t_out) / 1000, 2))
        mark = self._mark
        # 这一帧必须是起点之后才从编码器读出来的：恢复后旧世代迟到的回报不算「首帧显示」
        if t_present and mark is not None and t_out is not None and t_out >= mark[1]:
            self._mark = None
            self.log(f"{mark[0]}：首帧显示 {(now - mark[1]) / 1000:.0f} ms（世代 {epoch} seq {seq}）")

    def on_stats(self, payload):
        try:
            st = json.loads(payload)
        except ValueError:
            self.log(f"STATS 不是合法 JSON，已忽略：{payload[:80]!r}")
            return
        self.log(f"iPad {st}")
        if isinstance(st, dict):
            inflight, thermal = st.get("inflight_max", 0), st.get("thermal", 0)
            if isinstance(inflight, int) and isinstance(thermal, int):
                with self._lock:
                    changed, fps, epoch = self.fps.on_stats(inflight, thermal, time.monotonic()), self.fps.fps, self.epoch
                if changed:
                    self.cut(REFRESH, f"iPad 发热状态 {thermal}，帧率降到 {fps}", epoch)
                elif thermal >= FpsPolicy.THERMAL_SERIOUS and self.fps.top <= FpsPolicy.LOW and self._hot_note.ok(time.monotonic()):
                    self.log(f"iPad 发热状态 {thermal}：已经是 {fps} 帧，不再降帧率")

    def on_measure_result(self, payload):
        try:
            r = protocol.unpack_luma(payload)
            if r is not None:
                if self.probe is not None and r[0] == self.epoch:
                    self.probe.on_result(*r[1:], self.ctl.clock.offset_us)
                return
            block = protocol.unpack_readback(payload)
        except protocol.ProtocolError as e:  # 测量回传是附带的：坏了只记日志，不能断开控制连接
            self.log(f"iPad 的测量结果内容不合法，已忽略：{e}")
            return
        if block is not None and block[0] == self.epoch and hasattr(self.probe, "on_block"):  # 旧世代的回传丢掉
            self.probe.on_block(*block)

    def on_bye(self, payload):
        reason, text = protocol.unpack_bye(payload)
        self.ctl.end(f"iPad 说再见：reason={reason} {text}")

    def on_second(self):
        """每秒一次（控制发送线程）：写「PC {...}」统计行，推进降帧率的滞回，测量做完就收尾。"""
        d = self.stats.take()
        if d:
            self.log("PC " + json.dumps(d))
        backlog, self._backlog = self._backlog, False
        with self._lock:
            changed, fps, epoch = self.fps.on_second(backlog, time.monotonic()), self.fps.fps, self.epoch
        if changed:
            self.cut(REFRESH, f"连续 5 分钟没有积压，帧率升回 {fps}", epoch)
        if self.probe is not None and self.probe.done:
            self.ctl.end("测量完成")

    # ---- 画面：一个世代 = 一条画面连接 + 一个编码器进程 ----
    def cut(self, kind, text, epoch=None):
        """叫停当前世代（幂等）。epoch 给定时只在仍是那个世代时生效。在任何线程调用都不阻塞。

        关画面源要等编码器进程退出，可能要一会儿，而调用方可能是控制读线程或控制发送线程（卡住它光标就发不出去），
        所以放到后台线程去关；画面线程收尾时自己还会再关一次（close 可重复调用）。
        """
        with self._lock:
            if self._cut is not None or (epoch is not None and epoch != self.epoch):
                return
            self._cut = (kind, text)
            src, vsock = self._src, self._vsock
        if vsock is not None:
            _close(vsock)
        if src is not None:
            threading.Thread(target=src.close, daemon=True).start()

    def current_fps(self):
        with self._lock:
            return self.fps.fps

    def _on_realign(self, text):
        """一次重新对齐之后（画面线程）：计数、写日志、看要不要降帧率。"""
        with self._lock:
            self.realigns += 1
            n = self.realigns
            changed, fps = self.fps.on_realign(time.monotonic()), self.fps.fps
        self.log(f"重新对齐（第 {n} 次）：{text}")
        if changed:
            self.log(f"60 秒内多次重新对齐且 iPad 解码跟不上，帧率降到 {fps}")

    def video_loop(self):
        """在自己的线程里跑到会话结束。"""
        fails = 0
        while not self.ctl.stop.is_set():
            if self.paused:
                self._resume.wait(0.2)
                continue
            t0 = time.monotonic()
            cut, frames = self._run_epoch()
            if self.ctl.stop.is_set():
                break
            if cut is None:  # 没人叫停：画面源自己结束了，属异常
                fails = 0 if frames else fails + 1
                if fails == 5:
                    self.log("编码器连续 5 次启动失败，改为每 10 秒重试；请检查虚拟屏是否还在、显卡驱动是否正常")
                self.ctl.stop.wait(10 if fails >= 5 else max(0.0, 1.0 - (time.monotonic() - t0)))
                continue
            fails = 0
            kind, text = cut
            if kind == REALIGN:
                self._on_realign(text)
            elif kind == REFRESH:
                self.log(f"重启编码器：{text}")

    def _run_epoch(self):
        """跑一个世代，返回 (叫停原因或 None, 发出的帧数)。"""
        with self._lock:
            self.epoch = self.epoch % 0xFFFF + 1
            epoch, self._cut, self._src, self._vsock = self.epoch, None, None, None
            self.bp.reset()
            self._t_out = {}
            fps = self.fps.fps
        if self.paused:
            return (PAUSE, "iPad 暂停"), 0
        t_start = time.monotonic()
        try:
            vsock = self.open_conn()
        except OSError as e:
            self.ctl.end(f"画面连接建不起来：{e!r}")
            return (PAUSE, ""), 0
        try:
            control.handshake(vsock, protocol.ROLE_VIDEO, self.session_id, self.build)
            vsock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, self.SNDBUF)
            vsock.setblocking(False)
        except OSError as e:
            _close(vsock)
            self.ctl.end(f"画面连接握手失败：{e!r}")
            return (PAUSE, ""), 0
        try:
            src = self.source_factory(self.video_cmd(fps))
        except Exception as e:
            _close(vsock)
            self.log(f"编码器起不来：{e!r}")
            return None, 0
        with self._lock:
            self._src, self._vsock = src, vsock
            if self._cut is None and self.ctl.stop.is_set():
                self._cut = (PAUSE, "会话结束")  # 会话结束时的那次 cut 落在两个世代之间、被上面的清零抹掉了
            cut = self._cut
        slot = queue.SimpleQueue()  # 待发槽：正常情况下发送线程立刻取走，里面是空的
        sender = threading.Thread(target=self._send_loop, args=(epoch, vsock, slot), daemon=True)
        seq = 0
        try:
            if cut is None:
                self.tap.start_epoch()
                sender.start()
                for au in src.frames():
                    t_out = now_us()
                    if self._cut is not None or self.ctl.stop.is_set():
                        break
                    sps, pps, slices, idr = video.split_frame(au)
                    if not slices:
                        continue
                    if seq == 0:
                        if not (idr and sps and pps):
                            continue  # 每个世代的第一帧必须是完整帧
                        slot.put((None, 0, protocol.pack_config(epoch, self.size[0], self.size[1], fps,
                                                                 self.color[0], self.color[1], sps, pps)))
                        self.log(f"世代 {epoch}：{fps} 帧，启动到首帧 {(time.monotonic() - t_start) * 1000:.0f} ms")
                    if self._blocked:
                        with self._lock:
                            self.bp.on_overflow()
                    self.tap.add(seq, t_out, au)
                    slot.put((seq, t_out, protocol.pack_frame(epoch, seq, protocol.FLAG_IDR if idr else 0, t_out, slices)))
                    seq += 1
        finally:
            with self._lock:
                cut = self._cut
                if cut is None:
                    self._cut = (PAUSE, "")  # 让发送线程退出
            src.close()
            _close(vsock)
            if sender.ident is not None:
                sender.join(1)
        if cut is None and not self.ctl.stop.is_set():
            for _ in range(20):  # 管道读到头后，进程返回码和错误输出可能稍晚才就绪
                if src.returncode is not None:
                    break
                time.sleep(0.05)
            self.log(f"画面源自行结束：returncode={src.returncode}\n{src.stderr_tail()}")
        return cut, seq

    def _send_loop(self, epoch, vsock, slot):
        """画面发送线程：从待发槽取一条发一条；非阻塞写，写不进去时帧留在本进程里。"""
        try:
            while self._alive(epoch):
                try:
                    seq, t_out, msg = slot.get(timeout=0.05)
                except queue.Empty:
                    continue
                t0 = time.perf_counter()
                view = memoryview(msg)
                while view:
                    try:
                        view = view[vsock.send(view):]
                    except BlockingIOError:
                        self._blocked = True
                        select.select([], [vsock], [], 0.05)
                        if not self._alive(epoch):
                            return
                self._blocked = False
                if seq is None:
                    continue
                now = now_us()
                with self._lock:
                    self.bp.on_sent(seq, now)
                    self._t_out[seq] = t_out
                    self._t_out.pop(seq - 600, None)
                self.stats.add("bytes", len(msg))
                self.stats.add("send_ms", round((time.perf_counter() - t0) * 1000, 2))
                if self.probe is not None:
                    self.probe.on_frame(seq, t_out, len(msg))
        except (OSError, ValueError) as e:
            self.cut(REALIGN, f"画面连接发送失败：{e!r}", epoch)
        except Exception as e:  # 程序自己的错（比如测量探针抛异常）：不能悄悄死掉发送线程，重开一个世代
            self.log(f"画面发送线程出错：{e!r}")
            self.cut(REFRESH, "画面发送线程出错", epoch)
        finally:
            self._blocked = False

    def _alive(self, epoch):
        """发送线程每轮问一次：这个世代还在不在；顺便检查积压。"""
        with self._lock:
            if self._cut is not None or epoch != self.epoch or self.ctl.stop.is_set():
                return False
            reason = self.bp.check(now_us())
        if reason is not None:
            self.cut(REALIGN, reason, epoch)
            return False
        return True


def _close(sock):
    try:
        sock.close()
    except OSError:
        pass


def run_session(open_conn, video_cmd, rect, log, *, hook=None, source_factory=video.VideoSource,
                size=(1600, 1200), build="dev", tap=None, probe=None, current_pos=None,
                fps_top=60, adaptive_fps=True, color=(0, 0), hello_extra=None):
    """连上 iPad 跑一次会话，直到控制连接结束。

    open_conn()：返回一条连到 iPad 27100 端口的新连接（控制连接和每个世代的画面连接都用它开）。
    video_cmd(fps)：返回 ffmpeg 命令行。
    fps_top：这种模式的最高帧率（smooth、native 都是 60）；adaptive_fps=False 时帧率永远不变（回放实验用）。
    color：画面配置消息里的 (色彩矩阵, 范围)。
    hello_extra：并进控制连接握手的可选字段（显示方式 display、排队深度 queue）；画面连接的握手不带。
    current_pos(rect)：返回当前鼠标位置 (x, y, 是否在虚拟屏内) 或 None；连上后先发一次，iPad 不用等鼠标动才有光标。
    不给 hook 时它和钩子一起取自 cursor 模块；给了 hook（测试）就只在显式给了 current_pos 时才取。
    返回值："old-app"（iPad 上是没有握手的旧版 App）、"version"（协议版本不一致）、
    "done"（测量做完）、"ended"（其他原因结束，原因已写日志）。连不上时抛 ConnectionError / OSError。
    """
    session_id = secrets.token_hex(8)
    sock = open_conn()
    try:
        hello, reader, pending = control.handshake(sock, protocol.ROLE_CONTROL, session_id, build, extra=hello_extra)
    except control.HelloTimeout:
        _close(sock)
        return "old-app"
    except control.VersionMismatch as e:
        _close(sock)
        log(f"{e}，请更新{'电脑端' if isinstance(e.remote, int) and e.remote > protocol.VERSION else ' iPad App'}")
        return "version"
    except BaseException:
        _close(sock)
        raise
    log(f"握手完成，会话 {session_id}，iPad：{hello}")
    ctl = control.ControlChannel(sock, reader, pending, log, {}, SecondStats())
    s = Session(ctl, open_conn, video_cmd, log, session_id=session_id, build=build,
                source_factory=source_factory, size=size, tap=tap, probe=probe,
                fps_top=fps_top, adaptive_fps=adaptive_fps, color=color)
    if hook is None:
        from . import cursor  # 延迟导入：cursor 在导入时要用 ctypes.windll，非 Windows 上会失败
        hook = cursor.run_hook
        if current_pos is None:
            current_pos = cursor.current_pos
    if current_pos is not None:
        try:
            pos = current_pos(rect)
        except Exception as e:
            pos = None
            log(f"取不到当前鼠标位置，等鼠标动了再显示光标：{e!r}")
        if pos is not None:
            ctl.on_move(*pos)  # 钩子线程还没起，之后鼠标一动就被新位置覆盖

    def run_hook():
        try:
            # 第 4、5 个参数：事件到回调入口延迟（ms，丢掉 > 60000 的合成事件时间戳）、回调自身耗时（µs）
            hook(rect, ctl.on_move, ctl.stop,
                 lambda ms: ctl.stats.add("hook_ms", ms) if ms <= 60000 else None,
                 lambda us: ctl.stats.add("hook_cb_us", us))
        except Exception as e:
            log(f"鼠标钩子不可用，继续只推画面：{e!r}")

    threads = [threading.Thread(target=ctl.run_reader, daemon=True),
               threading.Thread(target=ctl.run_sender, daemon=True),
               threading.Thread(target=run_hook, daemon=True)]
    for t in threads:
        t.start()

    def cut_on_end():  # 画面线程可能正卡在读编码器的管道上（编码器不出帧），控制连接一结束就得把它叫醒
        ctl.stop.wait()
        s.cut(PAUSE, "会话结束")

    threading.Thread(target=cut_on_end, daemon=True).start()
    try:
        age = hello.get("active_ms")
        s.mark("连接" if not isinstance(age, int) else f"连接（iPad 回到前台已 {age} ms）")
        if probe is not None:
            if hasattr(probe, "attach"):
                probe.attach(ctl.send)       # 探针自己要往控制连接上发请求（回传一块）
            if getattr(probe, "luma", True):
                ctl.send(protocol.pack_measure(protocol.MEASURE_LUMA))
        s.video_loop()
    except OSError as e:
        ctl.end(f"控制连接发送失败：{e!r}")
    finally:
        ctl.end("会话收尾")
        s.cut(PAUSE, "会话结束")
        s.tap.close()
        _close(sock)
        for t in threads:
            t.join(1)
    log(f"会话结束：{ctl.end_reason}")
    return "done" if probe is not None and probe.done else "ended"
