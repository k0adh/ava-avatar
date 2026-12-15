import subprocess
import unittest
from unittest.mock import patch
import server


class CameraTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery(self):
        tools = await server.server.list_tools()
        self.assertEqual([t.name for t in tools], ["camera_snapshot"])

    @patch("server.subprocess.check_output")
    def test_frame(self, capture):
        capture.return_value = b"\xff\xd8test\xff\xd9"
        result = server.camera_snapshot().to_image_content()
        self.assertEqual(result.mimeType, "image/jpeg")
        self.assertEqual(capture.call_args.args[0][-1], "-")

    @patch("server.subprocess.check_output")
    def test_failure_releases_camera(self, capture):
        capture.side_effect = [subprocess.TimeoutExpired("fswebcam", 15),
                               subprocess.CalledProcessError(1, "fswebcam"), b"bad"]
        for _ in range(3):
            with self.assertRaises(RuntimeError):
                server.camera_snapshot()
            self.assertFalse(server.camera.locked())
