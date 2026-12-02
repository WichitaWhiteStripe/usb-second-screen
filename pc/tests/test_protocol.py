import plistlib
import socket
import struct
import threading
import unittest
from unittest import mock
from usbscreen import protocol as p
from usbscreen import usbmux


class ProtocolTest(unittest.TestCase):
    def test_encode_header(self):
        self.assertEqual(p.encode(p.VIDEO, b"abc"), b"\x04\x00\x00\x00\x03abc")

    def test_reader_handles_split_and_merged_chunks(self):
        stream = p.encode(p.STATS, b"{}") + p.encode(p.PING, b"12345678")
        r = p.MessageReader()
        self.assertEqual(r.feed(stream[:3]), [])
        self.assertEqual(r.feed(stream[3:9]), [(p.STATS, b"{}")])
        self.assertEqual(r.feed(stream[9:]), [(p.PING, b"12345678")])

    def test_cursor_payload(self):
        self.assertEqual(p.cursor_payload(0.25, 0.5, True), struct.pack(">ffB", 0.25, 0.5, 1))


class UsbmuxTest(unittest.TestCase):
    def test_pack_request_header(self):
        raw = usbmux.pack_request({"MessageType": "ListDevices"}, tag=7)
        length, version, mtype, tag = struct.unpack("<IIII", raw[:16])
        self.assertEqual((length, version, mtype, tag), (len(raw), 1, 8, 7))
        self.assertEqual(plistlib.loads(raw[16:])["MessageType"], "ListDevices")


def _reply_bytes(msg):
    body = plistlib.dumps(msg)
    return struct.pack("<IIII", 16 + len(body), 1, 8, 1) + body


def _fake_usbmux(raw_reply):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)

    def serve():
        try:
            conn, _ = srv.accept()
        except OSError:
            return
        finally:
            srv.close()
        with conn:
            conn.settimeout(3)
            head = usbmux._recv_exact(conn, 16)
            usbmux._recv_exact(conn, struct.unpack("<I", head[:4])[0] - 16)
            conn.sendall(raw_reply)

    threading.Thread(target=serve, daemon=True).start()
    return srv.getsockname()


class UsbmuxRobustnessTest(unittest.TestCase):
    def _list_against(self, raw_reply):
        with mock.patch.object(usbmux, "ADDR", _fake_usbmux(raw_reply)):
            return usbmux.list_devices()

    def test_error_result_raises_connection_error(self):
        with self.assertRaises(ConnectionError):
            self._list_against(_reply_bytes({"MessageType": "Result", "Number": 5}))

    def test_malformed_device_entries_are_skipped(self):
        good = {"DeviceID": 3, "Properties": {"SerialNumber": "ABC", "ConnectionType": "USB"}}
        raw = _reply_bytes({"DeviceList": [{"DeviceID": 9}, {"Properties": {}}, good]})
        self.assertEqual(self._list_against(raw), [{"id": 3, "udid": "ABC", "conn": "USB"}])

    def test_short_header_length_raises_connection_error(self):
        with self.assertRaises(ConnectionError):
            self._list_against(struct.pack("<IIII", 8, 1, 8, 1))

    def test_garbage_plist_raises_connection_error(self):
        with self.assertRaises(ConnectionError):
            self._list_against(struct.pack("<IIII", 16 + 5, 1, 8, 1) + b"hello")

    def test_connect_closes_socket_on_failure(self):
        a, b = socket.socketpair()
        self.addCleanup(b.close)
        b.sendall(struct.pack("<IIII", 8, 1, 8, 1))
        with mock.patch("socket.create_connection", return_value=a):
            with self.assertRaises(ConnectionError):
                usbmux.connect(1, 5000)
        self.assertEqual(a.fileno(), -1)


if __name__ == "__main__":
    unittest.main()
