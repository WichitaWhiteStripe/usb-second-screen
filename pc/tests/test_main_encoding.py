import os
import subprocess
import sys
import tempfile
import unittest

PC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@unittest.skipUnless(sys.platform == "win32", "__main__ 导入 cursor，仅 Windows")
class MainEncodingTest(unittest.TestCase):
    def test_redirected_log_is_utf8_even_if_default_is_gbk(self):
        # 模拟中文 Windows：把 Python 默认 IO 编码设成 gbk，再重定向到文件
        code = ("import sys;from usbscreen import __main__ as m;"
                "m.reconfigure_output();m.log('中文日志')")
        with tempfile.TemporaryFile() as f:
            env = dict(os.environ, PYTHONIOENCODING="gbk", PYTHONUTF8="0")
            subprocess.run([sys.executable, "-c", code], cwd=PC, env=env, stdout=f, check=True)
            f.seek(0)
            self.assertIn("中文日志", f.read().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
