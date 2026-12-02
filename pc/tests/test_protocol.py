import struct
import unittest
from usbscreen import protocol as p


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


if __name__ == "__main__":
    unittest.main()
