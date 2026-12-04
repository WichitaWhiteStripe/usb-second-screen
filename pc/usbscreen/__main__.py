import argparse
import os
import shlex
import socket
import sys
import threading
import time

PORT = 27100
SCREEN_RETRY_S = 10  # 找不到虚拟屏时的重试间隔
DISPLAY_SETTLE_S = 2  # 切了分辨率之后等桌面重新排好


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


def _scale_note(mode, rect):
    """日志里「缩放」那一小段：当前缩放；和这种模式的建议值不一样时提醒一句。读不到（非 Windows）返回空串。"""
    try:
        from . import display
        scale = display.scale_percent(rect)
    except Exception:
        return ""
    if scale is None:
        return ""
    if scale == mode.scale:
        return f"，缩放 {scale}%"
    return f"，缩放 {scale}%（{mode.name} 模式建议 {mode.scale}%，在「设置 → 系统 → 屏幕」里改）"


def _set_scale(display, mode):
    """把虚拟屏的缩放设成这种模式配的值。允许切屏（没有 --keep-display）时每次启动设一次，分辨率本来就对也会设。

    改了返回 True；设不成只记一行，不影响运行。
    """
    try:
        return display.ensure_scale(mode.scale, log)
    except Exception as e:
        log(f"没能把虚拟屏的缩放设成 {mode.scale}%：{e}（不影响运行；要改就在「设置 → 系统 → 屏幕」里手动改）")
        return False


def _display_hint(mode):
    """找不到屏时附在「重试」行后面的一段：虚拟屏现在的分辨率和该怎么办。读不到、或分辨率本来就对，返回空串。"""
    try:
        from . import display
        cur = display.find_virtual()[1][:2]
    except Exception:
        return ""
    if cur == (mode.width, mode.height):
        return ""
    return (f"（虚拟屏现在是 {cur[0]}x{cur[1]}，不是 {mode.name} 要的 {mode.width}x{mode.height}；"
            f"请在显示设置里把虚拟屏改成 {mode.width}x{mode.height}）")


def _no_hook(rect, on_move, stop, on_delay=None, on_cb_us=None):
    stop.wait()  # 回放实验不发光标


def supervise(a, rect=None, probe=None, stop=None, replay=None):
    """一直跑：等设备 → 连 → 跑会话 → 断了按退避间隔再连。probe 做完或 stop 置位后返回。

    rect 不给就在找屏循环里自己取（找不到虚拟屏每 SCREEN_RETRY_S 秒重试）。
    replay=(文件路径, 宽, 高, 帧率[, 帧表, 间隔列表]) 时不截屏：按这个帧率回放文件，不找虚拟屏、不切分辨率、不发光标、帧率不自动降。
    stop 置位后循环 1 秒内退出：停掉并等 DeviceWatcher，并关掉在用的连接让正在跑的会话结束；
    会话进行中设备被拔掉（watcher 报的设备号变了）也关连接，会话随之结束。
    """
    from . import session, usbmux, video
    from .backpressure import Throttle, retry_delay
    stop = stop or threading.Event()
    mode = video.MODES[getattr(a, "mode", "smooth")]
    capture = getattr(a, "capture", None) or video.CAPTURE
    enc_args = shlex.split(a.enc_args) if getattr(a, "enc_args", None) else None
    container = getattr(a, "container", None) or video.CONTAINER
    # 显示方式和排队深度：给了才放进握手，不给就由 iPad 用它自己的默认
    hello_extra = {k: v for k, v in (("display", getattr(a, "display", None)), ("queue", getattr(a, "queue", None)))
                   if v is not None}
    width, height = mode.width, mode.height
    switch = getattr(a, "switch", False)  # 只有真正要推画面的子命令才改显示模式

    out = None
    if replay is not None:
        path, width, height, fps, *more = replay
        frames = more[0] if more else video.load_frames(path)  # 只切一次，各世代共用
        gaps = more[1] if len(more) > 1 else None
        out, rect = "回放", (0, 0, width, height)
        extra = {"fps_top": fps, "adaptive_fps": False, "hook": _no_hook, "current_pos": lambda r: None,
                 "source_factory": lambda f: video.FileSource(path, f, frames=frames, gaps=gaps)}
        log(f"回放 {path}：{width}x{height}，{fps} 帧")
        log(f"模式 replay：{width}x{height}，{fps} 帧")  # 汇总按这一行认模式
    while out is None and not stop.is_set():
        try:
            if switch:
                switch = False  # 每次启动只主动切一次：切不成也不再试，之后的重试只找屏，免得反复折腾使用者的屏幕
                from . import display
                try:
                    changed = display.ensure_mode(width, height, log)
                    changed = _set_scale(display, mode) or changed  # 分辨率到位了才设缩放；切不成（上一行抛错）就不碰
                    if changed:
                        rect = None                   # 分辨率或缩放变了，原来的桌面矩形作废
                        stop.wait(DISPLAY_SETTLE_S)   # 等桌面重新排好再找屏
                except RuntimeError as e:
                    log(f"{e}；本次启动不再尝试切分辨率，按现在的分辨率找屏，找不到每 {SCREEN_RETRY_S:g} 秒重试")
                    try:
                        cur = display.find_virtual()[1][:2]
                    except Exception:
                        cur = None
                    other = next((x for x in video.MODES.values() if x.name != mode.name and (x.width, x.height) == cur), None)
                    if other is not None:  # 虚拟屏正好是另一种模式的尺寸：保证 iPad 有画面，就按那种模式跑
                        log(f"虚拟屏现在是 {cur[0]}x{cur[1]}，按 {other.name} 模式运行"
                            f"（想用 {mode.name} 请在显示设置里把虚拟屏改成 {width}x{height}）")
                        mode, width, height, rect = other, other.width, other.height, None
            out = video.find_output(a.ffmpeg, width, height)
            if rect is None:
                from . import cursor
                rect = cursor.monitor_rect(width, height)
        except RuntimeError as e:
            out = None
            log(f"{e}，每 {SCREEN_RETRY_S:g} 秒重试{_display_hint(mode)}")  # 带不带 --keep-display 都写明虚拟屏现在是多少
            stop.wait(SCREEN_RETRY_S)
    if stop.is_set():
        return
    if replay is None:
        log(f"虚拟屏 ddagrab output_idx={out}，桌面矩形 {rect}")
        log(f"模式 {mode.name}：{width}x{height}，{mode.fps} 帧，截屏路径 {capture}，"
            f"编码参数 {' '.join(enc_args) if enc_args else '默认'}，色彩 {video.path_color(capture)}"
            f"{_scale_note(mode, rect)}，封装 {container}")
        video_cmd = lambda fps: video.ffmpeg_cmd(a.ffmpeg, out, fps=fps, capture=capture, enc_args=enc_args,
                                                 container=container)
        extra = {"fps_top": mode.fps, "color": video.path_color(capture)}  # 回退可能改了 mode，循环之后再取
    else:
        video_cmd = lambda fps: fps  # 回放：「命令」就是帧率，交给 FileSource
    if hello_extra:
        extra["hello_extra"] = hello_extra
        log(f"显示方式 {hello_extra.get('display', '默认')}，排队 {hello_extra.get('queue', '默认')}（握手里告诉 iPad；实际生效的看 iPad 统计里的 display）")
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
                                             video_cmd, rect, session_log, size=(width, height), build=build,
                                             tap=tap, probe=probe, **extra)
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


def probe_screens(a, mode, cursor, display):
    """probe：只看不改。先列出所有已接入的显示器，再看虚拟屏，最后找这种模式对应的截屏序号；哪一步不成都接着往下报。"""
    from . import video
    for name, adapter, (w, h, hz) in display.list_displays():
        log(f"显示器 {name}（{adapter}）：{w}x{h}@{hz}")
    try:
        name, current, modes = display.find_virtual()
        log(f"虚拟屏 {name}：当前 {current[0]}x{current[1]}@{current[2]}，"
            f"模式表里有 2048x1536：{any(m[:2] == (2048, 1536) for m in modes)}，有 1600x1200：{any(m[:2] == (1600, 1200) for m in modes)}")
    except RuntimeError as e:
        log(str(e))
    try:
        rect = cursor.monitor_rect(mode.width, mode.height)
        log(f"{mode.name} 模式（{mode.width}x{mode.height}）的桌面矩形 {rect}{_scale_note(mode, rect)}")
        log(f"虚拟屏 ddagrab output_idx={video.find_output(a.ffmpeg, mode.width, mode.height)}")
    except RuntimeError as e:
        log(f"{e}（虚拟屏现在不是 {mode.name} 模式的分辨率；换 --mode 再看，或让 run 去切）")


def parse_size(text):
    """"2048x1536" → (2048, 1536)；格式不对返回 None。"""
    w, _, h = text.lower().partition("x")
    return (int(w), int(h)) if w.isdigit() and h.isdigit() and int(w) > 0 and int(h) > 0 else None


def offline_color(capture, matrix=None, full_range=False):
    """offline 没指定矩阵、范围时，按截屏路径配置里的 color 推：(1, 0) 是 BT.709 有限范围，(0, 0)（未指定）是 swscale 默认的 BT.601 有限范围。"""
    from . import video
    code, rng = video.CAPTURES[capture].color
    return matrix or ("bt709" if code == 1 else "bt601"), full_range or rng == 1


def replay(a, ap):
    """measure replay：把一个 .h264 文件按给定帧率推给 iPad，放 --minutes 分钟，最后打印汇总。不截屏，哪个平台都能跑。"""
    from . import measure, video
    size = parse_size(a.size)
    if not a.file or size is None or not 1 <= a.fps <= 120 or not a.minutes > 0:
        ap.error("measure replay 要 --file <h264 文件>，--size 形如 2048x1536，--fps 在 1～120，--minutes 大于 0")
    try:
        frames = video.load_frames(a.file)
    except (OSError, ValueError) as e:
        ap.error(f"回放文件不能用：{e}")
    gaps = []
    global _sink
    _sink = []
    stop = threading.Event()
    t = threading.Thread(target=supervise, args=(a, None, None, stop, (a.file, size[0], size[1], a.fps, frames, gaps)),
                         daemon=True)
    t.start()
    try:
        t.join(a.minutes * 60)
    except KeyboardInterrupt:
        pass
    stop.set()
    t.join(5)
    if gaps:  # 自证节拍：实际发帧间隔应当贴着 1000/fps
        log(f"回放节拍：间隔 p50/p95/max {measure.percentile(gaps, 50):.2f}/{measure.percentile(gaps, 95):.2f}/"
            f"{max(gaps):.2f} ms（目标 {1000 / a.fps:.2f} ms，{len(gaps)} 个间隔）")
    print(measure.format_summary(measure.summarize_log(_sink)), flush=True)


DEFAULT_MODE = "smooth"  # 使用者选定过渡方案后改这里（里程碑 2 任务 15）
# 解释器在线程之间切换的间隔（毫秒）。None 是 Python 默认的 5 ms：控制读线程、鼠标钩子回调要等别的线程让出解释器锁，
# 最坏等满这么久。规格 6.2 的实验项；实测结论和取值见 docs/notes/step2-m3-experiments.md
SWITCH_MS = None


def apply_switch_interval(ms):
    """把解释器的线程切换间隔设成 ms 毫秒（None 时用 SWITCH_MS，再是 None 就不动）。返回实际设的值或 None。"""
    ms = SWITCH_MS if ms is None else ms
    if ms is None:
        return None
    sys.setswitchinterval(ms / 1000)
    log(f"解释器线程切换间隔 {ms:g} ms")
    return ms


def main(argv=None):
    from . import protocol, video  # 只用它们的几张表（模式、截屏路径、显示方式）；不碰 Windows 接口
    reconfigure_output()
    ap = argparse.ArgumentParser(prog="usbscreen")
    ap.add_argument("command", choices=["run", "probe", "measure", "summarize", "offline"])
    ap.add_argument("arg", nargs="?", help="measure 后跟 timer、chart、latency、fidelity 或 replay；summarize 后跟日志文件路径")
    ap.add_argument("--file", help="measure replay：要回放的 .h264 文件")
    ap.add_argument("--size", default="2048x1536", help="measure replay：文件的分辨率，如 2048x1536")
    ap.add_argument("--fps", type=int, default=30, help="measure replay：按多少帧每秒发")
    ap.add_argument("--minutes", type=float, default=2, help="measure replay：放多久")
    ap.add_argument("--ref", help="offline：无损参考片段")
    ap.add_argument("--out", default=os.path.join("..", ".superpowers", "m2", "offline"),
                    help="offline：输出目录（各候选的码流和 PSNR 记录；默认在仓库里已被忽略的 .superpowers 下）")
    ap.add_argument("--matrix", choices=["bt709", "bt601"], help="offline：码流实际用的色彩矩阵（不写就按 --capture 路径的色彩推）")
    ap.add_argument("--full-range", action="store_true", help="offline：码流是全范围（不写就按 --capture 路径推）")
    ap.add_argument("--only", help="offline：只跑这几个候选，逗号分隔")
    ap.add_argument("--paths", action="store_true", help="offline：不筛编码参数，改为逐条试截屏到编码器的转色路径")
    ap.add_argument("--ffmpeg", default=r"bin\ffmpeg.exe")
    ap.add_argument("--mode", choices=["smooth", "native"], default=DEFAULT_MODE,
                    help="smooth：1600×1200 的 60 帧；native：iPad 原生 2048×1536 的 60 帧")
    ap.add_argument("--keep-display", action="store_true", help="不切换虚拟屏的分辨率、也不改它的缩放（分辨率不对就等着）")
    ap.add_argument("--capture", choices=sorted(video.CAPTURES), help="截屏到编码器的路径（实验用，默认见 video.CAPTURE）")
    ap.add_argument("--enc-args", help='替换默认编码参数（实验用），例如 "-usage ultralowlatency -rc cbr -b:v 15M -maxrate 20M"；默认见 video.ENC_ARGS')
    ap.add_argument("--container", choices=list(video.CONTAINERS),
                    help="ffmpeg 输出的封装（实验用，默认见 video.CONTAINER）：h264 是裸码流，flv 每帧带长度、不用等下一帧")
    ap.add_argument("--display", choices=list(protocol.DISPLAYS),
                    help="iPad 怎么显示（对比实验用，不写用 iPad 的默认）：immediate 解完就显示；layer 按刷新节拍；"
                         "timed 按节拍且帧带显示时刻；contents 直接设图层内容；metal 自己画")
    ap.add_argument("--queue", type=int, choices=list(protocol.QUEUES),
                    help="按节拍显示时最多排几帧（对比实验用）：1 只留最新，2 多垫一帧")
    ap.add_argument("--switch-ms", type=float,
                    help="解释器线程切换间隔，毫秒（实验用，0.1～100；不写用 SWITCH_MS，再没有就是 Python 默认的 5）")
    ap.add_argument("--scale", type=int, help="measure chart：虚拟屏的 Windows 缩放百分比（不写就读系统当前值）")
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
    if a.command == "offline":
        from . import offline
        size, names = parse_size(a.size), a.only.split(",") if a.only else None
        if a.paths and size is not None:
            offline.probe_paths(a.ffmpeg, a.out, a.fps, size, names=[a.capture] if a.capture else None,
                                enc_args=shlex.split(a.enc_args) if a.enc_args else None,
                                ffprobe=os.path.join(os.path.dirname(a.ffmpeg), "ffprobe.exe"))
            return
        if not a.ref or size is None or any(n not in offline.CANDIDATES for n in names or []):
            ap.error(f"offline 要 --ref <参考片段>、--size 形如 2048x1536；--only 可选：{'、'.join(offline.CANDIDATES)}")
        ffprobe = os.path.join(os.path.dirname(a.ffmpeg), "ffprobe.exe")
        capture = a.capture or video.CAPTURE
        matrix, full = offline_color(capture, a.matrix, a.full_range)
        print(f"离线筛选：截屏路径 {capture}，按 {matrix} {'全' if full else '有限'}范围算 PSNR"
              f"（{'命令行指定' if a.matrix or a.full_range else '按该路径的色彩推'}）", flush=True)
        offline.screen(a.ffmpeg, ffprobe, a.ref, a.out, a.fps, size, capture, matrix, full, names=names)
        return
    a.switch = not a.keep_display
    if a.switch_ms is not None and not 0.1 <= a.switch_ms <= 100:
        ap.error("--switch-ms 在 0.1～100 之间")
    apply_switch_interval(a.switch_ms)
    if a.command == "measure" and a.arg == "replay":
        return replay(a, ap)
    if a.command == "run":
        supervise(a)  # 虚拟屏和桌面矩形在 supervise 里找，找不到每 10 秒重试
        return
    from . import cursor, display  # 以下都要 Windows：延迟导入，别的平台跑测试时不报错
    mode = video.MODES[a.mode]
    if a.command == "probe":
        return probe_screens(a, mode, cursor, display)
    if a.switch and a.command == "measure" and a.arg in ("latency", "fidelity"):
        # 自己推画面的测量：先把虚拟屏切到这种模式的分辨率，窗口才能按它铺满
        try:
            changed = display.ensure_mode(mode.width, mode.height, log)
            if _set_scale(display, mode) or changed:
                time.sleep(DISPLAY_SETTLE_S)
        except RuntimeError as e:
            log(f"{e}；本次启动不再尝试切分辨率")
    try:
        rect = cursor.monitor_rect(mode.width, mode.height)
    except RuntimeError as e:
        log(str(e))
        return 1
    if a.command == "measure":
        if a.arg not in ("timer", "chart", "latency", "fidelity"):
            ap.error("measure 后面要跟 timer、chart、latency、fidelity 或 replay")
        from . import measure_ui
        if a.arg == "timer":
            measure_ui.run_timer(rect, cursor.primary_size())
        elif a.arg == "chart":
            scale = a.scale or display.scale_percent(rect) or 150
            log(f"测试图：{mode.width}x{mode.height}，缩放 {scale}%")
            measure_ui.run_chart(rect, scale)
        elif a.arg == "fidelity":
            from . import capture as screen_capture, fidelity
            scale = a.scale or display.scale_percent(rect) or 150
            pr = fidelity.FidelityProbe((mode.width, mode.height), screen_capture.grab, video.path_color(a.capture))
            shaker, stop = measure_ui.Shaker(), threading.Event()
            a.switch = False  # 上面已经切过了，supervise 线程不再切
            t = threading.Thread(target=supervise, args=(a, rect, pr, stop), daemon=True)
            t.start()
            threading.Thread(target=pr.run, args=(rect, shaker.shake), daemon=True).start()
            measure_ui.run_fidelity(rect, scale, shaker, lambda: pr.done or not t.is_alive())
            stop.set()
            t.join(5)
            print(f"模式 {mode.name}，缩放 {scale}%", flush=True)
            print(pr.report(), flush=True)
            return 0 if pr.ok else 1  # 中断或没收到回传算失败
        else:
            from . import clock, measure, probe as probe_mod
            global _sink
            _sink = []
            pr, stop = probe_mod.LatencyProbe(a.flips), threading.Event()
            a.switch = False  # 上面已经切过了，supervise 线程不再切
            t = threading.Thread(target=supervise, args=(a, rect, pr, stop), daemon=True)
            t.start()
            measure_ui.run_flips(rect, pr.on_flip, lambda: pr.done or not t.is_alive(), clock.now_us)
            stop.set()
            t.join(5)
            print(pr.report(), flush=True)
            print(measure.format_summary(measure.summarize_log(_sink)), flush=True)
        return


if __name__ == "__main__":
    sys.exit(main())
