import contextlib
import io
import os
import tempfile
import unittest
from unittest import mock

from usbscreen import __main__ as m


class SummarizeCommandTest(unittest.TestCase):
    def run_main(self, argv):
        out = io.StringIO()
        with mock.patch.object(m, "reconfigure_output"), contextlib.redirect_stdout(out):
            m.main(argv)
        return out.getvalue()

    def test_summarize_prints_table_without_windows_modules(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "run.log")
            with open(path, "w", encoding="utf-8") as f:
                f.write("10:00:01 iPad {'decode_fps': 60, 'decode_errors': 2, 'decode_ms_avg': 13.0, 'decode_ms_max': 14.0}\n")
                f.write('10:00:01 PC {"bytes": [10, 30], "send_ms": [0.1, 0.2]}\n')
            text = self.run_main(["summarize", path])
        self.assertIn("解码错误合计: 2", text)
        self.assertIn("每帧字节 最大: 30", text)

    def test_summarize_needs_path(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_main(["summarize"])


if __name__ == "__main__":
    unittest.main()
