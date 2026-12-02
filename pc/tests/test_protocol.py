import plistlib
import struct
import unittest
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


if __name__ == "__main__":
    unittest.main()
