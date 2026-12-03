import plistlib
import socket
import struct
import threading
import time
import unittest
from unittest import mock

from usbscreen import usbmux


def frame(msg):
    body = plistlib.dumps(msg)
    return struct.pack("<IIII", 16 + len(body), 1, 8, 0) + body


ATTACH_USB = {"MessageType": "Attached", "DeviceID": 4, "Properties": {"ConnectionType": "USB", "SerialNumber": "X"}}
ATTACH_NET = {"MessageType": "Attached", "DeviceID": 5, "Properties": {"ConnectionType": "Network"}}
DETACH = {"MessageType": "Detached", "DeviceID": 4}


class FakeMux:
    """假的 usbmux 服务：每个连接读一条请求，Listen 走 on_listen(conn)，ListDevices 回 self.devices。"""

    def __init__(self, on_listen):
        self.on_listen, self.devices, self.listens = on_listen, [], 0
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(8)
        self.addr = self.srv.getsockname()
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn):
        with conn:
            try:
                req = usbmux._read_plist(conn)
                if req["MessageType"] == "Listen":
                    self.listens += 1
                    self.on_listen(conn)
                else:
                    conn.sendall(frame({"DeviceList": self.devices}))
            except (ConnectionError, OSError):
                pass

    def close(self):
        self.srv.close()


class ParseEventTest(unittest.TestCase):
    def test_attached_detached_and_noise(self):
        self.assertEqual(usbmux.parse_event(ATTACH_USB), ("attached", 4, "USB"))
        self.assertEqual(usbmux.parse_event(ATTACH_NET), ("attached", 5, "Network"))
        self.assertEqual(usbmux.parse_event(DETACH), ("detached", 4, ""))
        self.assertIsNone(usbmux.parse_event({"MessageType": "Result", "Number": 0}))
        self.assertIsNone(usbmux.parse_event({"MessageType": "Attached"}))
        self.assertEqual(usbmux.parse_event({"MessageType": "Attached", "DeviceID": 9}), ("attached", 9, ""))


class ListenTest(unittest.TestCase):
    def test_yields_events_then_raises_when_service_closes(self):
        def on_listen(conn):
            conn.sendall(frame({"MessageType": "Result", "Number": 0}) + frame(ATTACH_USB) + frame(DETACH))

        mux = FakeMux(on_listen)
        self.addCleanup(mux.close)
        got = []
        with mock.patch.object(usbmux, "ADDR", mux.addr), self.assertRaises(ConnectionError):
            for ev in usbmux.listen():
                got.append(ev)
        self.assertEqual(got, [("attached", 4, "USB"), ("detached", 4, "")])

    def test_refused_listen_raises(self):
        mux = FakeMux(lambda conn: conn.sendall(frame({"MessageType": "Result", "Number": 1})))
        self.addCleanup(mux.close)
        with mock.patch.object(usbmux, "ADDR", mux.addr), self.assertRaises(ConnectionError):
            next(usbmux.listen())


class DeviceWatcherTest(unittest.TestCase):
    def wait_for(self, cond, timeout=3):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.01)
        return False

    def test_tracks_usb_devices_from_events_only(self):
        go = threading.Event()

        def on_listen(conn):
            conn.sendall(frame({"MessageType": "Result", "Number": 0}) + frame(ATTACH_NET) + frame(ATTACH_USB))
            go.wait(5)
            conn.sendall(frame(DETACH))
            time.sleep(5)

        mux = FakeMux(on_listen)
        self.addCleanup(mux.close)
        with mock.patch.object(usbmux, "ADDR", mux.addr):
            w = usbmux.DeviceWatcher()
            self.addCleanup(w.stop)
            self.assertIsNone(w.device())
            w.start()
            self.assertTrue(self.wait_for(lambda: w.device() == 4))   # 无线的 5 不算
            self.assertTrue(w.changed.is_set())
            w.changed.clear()
            go.set()
            self.assertTrue(w.changed.wait(3))
            self.assertIsNone(w.device())

    def test_falls_back_to_polling_when_listen_is_refused(self):
        mux = FakeMux(lambda conn: conn.sendall(frame({"MessageType": "Result", "Number": 1})))
        self.addCleanup(mux.close)
        mux.devices = [{"DeviceID": 7, "Properties": {"ConnectionType": "USB", "SerialNumber": "Y"}}]
        with mock.patch.object(usbmux, "ADDR", mux.addr), mock.patch.object(usbmux.DeviceWatcher, "POLL", 0.05):
            w = usbmux.DeviceWatcher()
            self.addCleanup(w.stop)
            w.start()
            self.assertTrue(self.wait_for(lambda: w.device() == 7))
            mux.devices = []
            self.assertTrue(self.wait_for(lambda: w.device() is None))
            self.assertTrue(self.wait_for(lambda: mux.listens >= 3))   # 轮询期间一直在重试订阅


if __name__ == "__main__":
    unittest.main()
