import unittest
from usbscreen import video


class FfmpegCmdTest(unittest.TestCase):
    def test_cmd_contains_capture_and_low_latency_encode(self):
        cmd = video.ffmpeg_cmd("ffmpeg.exe", 1)
        joined = " ".join(cmd)
        self.assertIn("ddagrab=output_idx=1:framerate=60:draw_mouse=0,hwdownload,format=bgra,format=nv12", joined)
        self.assertNotIn("device_idx", joined)
        self.assertIn("-c:v h264_amf", joined)
        # 实机验收对比过 30M/2 秒关键帧：看不出更清楚，慢帧反而从 24 秒增到 71 秒，抖得更频繁，所以保持 15M/10 秒
        self.assertIn("-b:v 15M", joined)
        self.assertIn("-maxrate 20M", joined)
        self.assertIn("-bf 0", joined)
        self.assertIn(f"-g {video.GOP}", joined)  # 第 2 步里程碑 1 起不发周期关键帧
        self.assertIn("-bsf:v dump_extra", joined)
        self.assertEqual(cmd[-3:], ["-f", "h264", "pipe:1"])

    def test_parse_resolution_from_ffmpeg_log(self):
        log = "  Stream #0:0: Video: wrapped_avframe, d3d11, 1600x1200 [SAR 1:1 DAR 4:3], 1 fps, 1 tbr, 1000k tbn"
        self.assertEqual(video.parse_resolution(log), (1600, 1200))
        self.assertIsNone(video.parse_resolution("Generic error in an external library"))


if __name__ == "__main__":
    unittest.main()
