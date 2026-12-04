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
        self.on_listen, self.devices, self.listens, self.accepts = on_listen, [], 0, 0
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
            self.accepts += 1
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


class ReadPlistTest(unittest.TestCase):
    def test_malformed_xml_becomes_connection_error(self):
        a, b = socket.socketpair()
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        body = b"<?xml version='1.0'?><plist><dict><key>x</plist>"
        a.sendall(struct.pack("<IIII", 16 + len(body), 1, 8, 0) + body)
        with self.assertRaises(ConnectionError):
            usbmux._read_plist(b)


class DeviceWatcherTest(unittest.TestCase):
    def wait_for(self, cond, timeout=3):
        end = time.time() + timeout
        while time.time() < end:
            if cond():
                return True
            time.sleep(0.01)
        return False

    def make_mux(self, on_listen):
        mux = FakeMux(on_listen)
        self.addCleanup(mux.close)
        return mux

    def test_tracks_usb_devices_from_events_only(self):
        go, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def on_listen(conn):
            conn.sendall(frame({"MessageType": "Result", "Number": 0}) + frame(ATTACH_NET) + frame(ATTACH_USB))
            go.wait(5)
            conn.sendall(frame(DETACH))
            release.wait(10)

        mux = self.make_mux(on_listen)
        with mock.patch.object(usbmux, "ADDR", mux.addr):
            w = usbmux.DeviceWatcher()
            try:
                self.assertIsNone(w.device())
                w.start()
                self.assertTrue(self.wait_for(lambda: w.device() == 4))   # 无线的 5 不算
                self.assertTrue(w.changed.is_set())
                w.changed.clear()
                go.set()
                self.assertTrue(w.changed.wait(3))
                self.assertIsNone(w.device())
            finally:
                w.stop()
                w.join(2)

    def test_falls_back_to_polling_when_listen_is_refused(self):
        mux = self.make_mux(lambda conn: conn.sendall(frame({"MessageType": "Result", "Number": 1})))
        mux.devices = [{"DeviceID": 7, "Properties": {"ConnectionType": "USB", "SerialNumber": "Y"}}]
        with mock.patch.object(usbmux, "ADDR", mux.addr), mock.patch.object(usbmux.DeviceWatcher, "POLL", 0.05):
            w = usbmux.DeviceWatcher()
            try:
                w.start()
                self.assertTrue(self.wait_for(lambda: w.device() == 7))
                mux.devices = []
                self.assertTrue(self.wait_for(lambda: w.device() is None))
                self.assertTrue(self.wait_for(lambda: mux.listens >= 3))   # 轮询期间一直在重试订阅
            finally:
                w.stop()
                w.join(2)

    def test_stop_unblocks_thread_and_stops_connecting(self):
        release = threading.Event()
        self.addCleanup(release.set)

        def on_listen(conn):
            conn.sendall(frame({"MessageType": "Result", "Number": 0}) + frame(ATTACH_USB))
            release.wait(10)

        mux = self.make_mux(on_listen)
        with mock.patch.object(usbmux, "ADDR", mux.addr), mock.patch.object(usbmux.DeviceWatcher, "POLL", 0.05):
            w = usbmux.DeviceWatcher()
            w.start()
            self.assertTrue(self.wait_for(lambda: w.device() == 4))
            t0 = time.time()
            w.stop()
            w.join(1)
            self.assertLess(time.time() - t0, 1)
            self.assertFalse(w._thread.is_alive())
            n = mux.accepts
            time.sleep(0.3)
            self.assertEqual(mux.accepts, n)

    def test_baseline_on_subscribe_drops_device_unplugged_during_polling(self):
        gate, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        self.addCleanup(gate.set)

        def on_listen(conn):
            if mux.listens == 1:
                conn.sendall(frame({"MessageType": "Result", "Number": 1}))
                return
            gate.wait(5)
            conn.sendall(frame({"MessageType": "Result", "Number": 0}))
            release.wait(10)

        mux = self.make_mux(on_listen)
        mux.devices = [{"DeviceID": 7, "Properties": {"ConnectionType": "USB", "SerialNumber": "Y"}}]
        with mock.patch.object(usbmux, "ADDR", mux.addr), mock.patch.object(usbmux.DeviceWatcher, "POLL", 0.05):
            w = usbmux.DeviceWatcher()
            try:
                w.start()
                self.assertTrue(self.wait_for(lambda: w.device() == 7))
                mux.devices = []          # 轮询转订阅的空档里拔掉
                gate.set()
                self.assertTrue(self.wait_for(lambda: w.device() is None))
            finally:
                w.stop()
                w.join(2)

    def test_survives_malformed_reply_and_unexpected_exception(self):
        bad = struct.pack("<IIII", 16 + 20, 1, 8, 0) + b"<plist><dict><key>x</p"
        mux = self.make_mux(lambda conn: conn.sendall(bad))
        real, calls = usbmux.list_devices, []

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError("boom")
            return real()

        mux.devices = [{"DeviceID": 7, "Properties": {"ConnectionType": "USB", "SerialNumber": "Y"}}]
        with mock.patch.object(usbmux, "ADDR", mux.addr), mock.patch.object(usbmux.DeviceWatcher, "POLL", 0.05), \
                mock.patch.object(usbmux, "list_devices", flaky):
            w = usbmux.DeviceWatcher()
            try:
                w.start()
                self.assertTrue(self.wait_for(lambda: w.device() == 7))
                self.assertTrue(w._thread.is_alive())
            finally:
                w.stop()
                w.join(2)


if __name__ == "__main__":
    unittest.main()
