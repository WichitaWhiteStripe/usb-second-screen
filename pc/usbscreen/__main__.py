import argparse
import os
import socket
import sys
import threading
import time

WIDTH, HEIGHT, PORT = 1600, 1200, 27100
SCREEN_RETRY_S = 10  # 找不到虚拟屏时的重试间隔


_sink = None  # measure latency 用：把日志行也收下来，测完交给 summarize


def log(msg):
    t = time.time()
    line = time.strftime("%H:%M:%S", time.localtime(t)) + ".%03d %s" % (t % 1 * 1000, msg)
    print(line, flush=True)
    if _sink is not None:
        _sink.append(line)


def reconfigure_output():
    # 重定向到文件时中文 Windows 默认写 GBK；统一成 UTF-8，日志才能被 utf-8 读回
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def supervise(a, rect=None, probe=None, stop=None):
    """一直跑：等设备 → 连 → 跑会话 → 断了按退避间隔再连。probe 做完或 stop 置位后返回。

    rect 不给就在找屏循环里自己取（找不到虚拟屏每 SCREEN_RETRY_S 秒重试）。
    stop 置位后循环 1 秒内退出：停掉并等 DeviceWatcher，并关掉在用的连接让正在跑的会话结束；
    会话进行中设备被拔掉（watcher 报的设备号变了）也关连接，会话随之结束。
    """
    from . import session, usbmux, video
    from .backpressure import Throttle, retry_delay
    stop = stop or threading.Event()

    out = None
    while out is None and not stop.is_set():
        try:
            out = video.find_output(a.ffmpeg, WIDTH, HEIGHT)
            if rect is None:
                from . import cursor
                rect = cursor.monitor_rect(WIDTH, HEIGHT)
        except RuntimeError as e:
            out = None
            log(f"{e}，每 {SCREEN_RETRY_S:g} 秒重试")
            stop.wait(SCREEN_RETRY_S)
    if stop.is_set():
        return
    log(f"虚拟屏 ddagrab output_idx={out}，桌面矩形 {rect}")
    tap = video.StreamTap(a.dump_dir, record=a.record)
    watcher = usbmux.DeviceWatcher()
    watcher.start()
    conns, finished, cur = [], threading.Event(), {"dev": None}

    def close_conns():
        for c in list(conns):
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            c.close()
        conns.clear()

    def guard():  # 会话本身不看 stop 和设备变化；关掉连接它就会结束
        while not (stop.is_set() or finished.is_set()):
            stop.wait(0.2)
            dev = cur["dev"]
            if dev is not None and watcher.device() != dev:
                close_conns()
        if stop.is_set():
            close_conns()

    threading.Thread(target=guard, daemon=True).start()

    def open_conn(dev):
        c = usbmux.connect(dev, PORT)
        conns.append(c)
        if stop.is_set():
            c.close()
            raise ConnectionError("已停止")
        return c

    state = None  # 只在状态变化时记日志
    old_app, version_msg = Throttle(60), Throttle(60)

    def session_log(msg):
        if "请更新" in msg and not version_msg.ok(time.monotonic()):
            return  # 协议版本不一致每分钟最多记一次（这条日志由 session 写）
        log(msg)

    lost_at, last_dev = time.monotonic(), None
    build = os.environ.get("USBSCREEN_BUILD", "dev")
    try:
        while not stop.is_set():
            dev = watcher.device()
            if dev is None:
                last_dev = None
                if state != "wait":
                    state = "wait"
                    log("等待 iPad 接入（USB）")
                if watcher.changed.wait(0.2):
                    watcher.changed.clear()
                lost_at = time.monotonic()
                continue
            if dev != last_dev:
                last_dev = dev
                log(f"iPad 已接入（USB，设备号 {dev}）")
            started = time.monotonic()
            cur["dev"] = dev
            try:
                result = session.run_session(lambda: open_conn(dev),
                                             lambda fps: video.ffmpeg_cmd(a.ffmpeg, out, fps=fps),
                                             rect, session_log, size=(WIDTH, HEIGHT), build=build, tap=tap,
                                             probe=probe)
            except (ConnectionError, OSError) as e:
                if stop.is_set():
                    break
                if state != "conn-err":
                    state = "conn-err"
                    log(f"连不上 iPad（持续重试）：{e}")
                stop.wait(retry_delay(time.monotonic() - lost_at))
                continue
            except Exception as e:
                log(f"会话异常：{e!r}")
                result = "ended"
            finally:
                cur["dev"] = None
                conns.clear()
            if result == "done":
                return
            if result in ("old-app", "version"):
                if result == "old-app" and old_app.ok(time.monotonic()):
                    log("iPad 上的 App 版本过旧，需要重新安装")
                stop.wait(1.0)
                continue
            state = None
            if time.monotonic() - started >= 2:  # 撑了 2 秒以上才算「刚断开」；秒退的会话沿用上次的 lost_at，间隔自然退避
                lost_at = time.monotonic()
            stop.wait(retry_delay(time.monotonic() - lost_at))
    finally:
        finished.set()
        watcher.stop()
        watcher.join(2)


def main(argv=None):
    reconfigure_output()
    ap = argparse.ArgumentParser(prog="usbscreen")
    ap.add_argument("command", choices=["run", "probe", "measure", "summarize"])
    ap.add_argument("arg", nargs="?", help="measure 后跟 timer、chart 或 latency；summarize 后跟日志文件路径")
    ap.add_argument("--ffmpeg", default=r"bin\ffmpeg.exe")
    ap.add_argument("--scale", type=int, default=150, help="measure chart：虚拟屏的 Windows 缩放百分比")
    ap.add_argument("--flips", type=int, default=200, help="measure latency：要配成多少次翻转")
    ap.add_argument("--dump-dir", default="decode-dumps", help="iPad 报解码错误时，出错前 2 秒的码流存到这里")
    ap.add_argument("--record", action="store_true", help="另把每个世代的完整码流写到 --dump-dir（排查解码错误时用）")
    a = ap.parse_args(argv)
    if a.command == "summarize":
        if not a.arg:
            ap.error("summarize 后面要跟日志文件路径")
        from . import measure  # 汇总只用纯计算，WSL 上也能跑
        with open(a.arg, encoding="utf-8", errors="replace") as f:
            print(measure.format_summary(measure.summarize_log(f)))
        return
    if a.command == "run":
        supervise(a)  # 虚拟屏和桌面矩形在 supervise 里找，找不到每 10 秒重试
        return
    from . import cursor  # 以下都要 Windows：延迟导入，别的平台跑测试时不报错
    rect = cursor.monitor_rect(WIDTH, HEIGHT)
    if a.command == "measure":
        if a.arg not in ("timer", "chart", "latency"):
            ap.error("measure 后面要跟 timer、chart 或 latency")
        from . import measure_ui
        if a.arg == "timer":
            measure_ui.run_timer(rect, cursor.primary_size())
        elif a.arg == "chart":
            measure_ui.run_chart(rect, a.scale)
        else:
            from . import clock, measure, probe as probe_mod
            global _sink
            _sink = []
            pr, stop = probe_mod.LatencyProbe(a.flips), threading.Event()
            t = threading.Thread(target=supervise, args=(a, rect, pr, stop), daemon=True)
            t.start()
            measure_ui.run_flips(rect, pr.on_flip, lambda: pr.done or not t.is_alive(), clock.now_us)
            stop.set()
            t.join(5)
            print(pr.report(), flush=True)
            print(measure.format_summary(measure.summarize_log(_sink)), flush=True)
        return
    if a.command == "probe":
        from . import video
        log(f"虚拟屏 ddagrab output_idx={video.find_output(a.ffmpeg, WIDTH, HEIGHT)}，桌面矩形 {rect}")
        return


if __name__ == "__main__":
    sys.exit(main())
