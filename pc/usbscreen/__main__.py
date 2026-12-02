import argparse
import sys
import time

from . import cursor, session, usbmux, video

WIDTH, HEIGHT, PORT = 1600, 1200, 27100


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def reconfigure_output():
    # 重定向到文件时中文 Windows 默认写 GBK；统一成 UTF-8，日志才能被 utf-8 读回
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")


def main():
    reconfigure_output()
    ap = argparse.ArgumentParser(prog="usbscreen")
    ap.add_argument("command", choices=["run", "probe"])
    ap.add_argument("--ffmpeg", default=r"bin\ffmpeg.exe")
    a = ap.parse_args()
    out = video.find_output(a.ffmpeg, WIDTH, HEIGHT)
    rect = cursor.monitor_rect(WIDTH, HEIGHT)
    log(f"虚拟屏 ddagrab output_idx={out}，桌面矩形 {rect}")
    if a.command == "probe":
        return
    cmd = video.ffmpeg_cmd(a.ffmpeg, out)
    state = None  # 只在状态变化时记日志，避免每 2 秒刷屏

    def note(new, msg):
        nonlocal state
        if state != new:
            state = new
            log(msg)

    while True:
        try:
            usb = [d for d in usbmux.list_devices() if d["conn"] == "USB"]
        except (ConnectionError, OSError) as e:
            note("list-err", f"查询设备失败，持续重试：{e}"); time.sleep(2); continue
        if not usb:
            note("wait", "等待 iPad 接入（USB）"); time.sleep(2); continue
        try:
            sock = usbmux.connect(usb[0]["id"], PORT)
        except (ConnectionError, OSError) as e:
            note("conn-err", f"连不上 iPad（持续重试）：{e}"); time.sleep(2); continue
        state = "connected"
        log("已连上 iPad，开始推流")
        try:
            session.run_once(sock, cmd, rect, log)
        except Exception as e:
            log(f"会话异常：{e!r}")
        log("连接结束，2 秒后重连")
        time.sleep(2)


if __name__ == "__main__":
    sys.exit(main())
