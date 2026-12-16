import subprocess
from pathlib import Path
import unittest
from unittest.mock import patch
import server


class CameraTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery(self):
        tools = await server.server.list_tools()
        self.assertCountEqual([t.name for t in tools], ["head_probe", "controller_key_test", "camera_snapshot", "camera_head", "stage_update", "update_status"])

    @patch("server.subprocess.run")
    def test_frame(self, capture):
        def save(args, **kwargs):
            Path(args[-1]).write_bytes(b"\xff\xd8test\xff\xd9")
            return subprocess.CompletedProcess(args, 0, b"status", b"")
        capture.side_effect = save
        result = server.camera_snapshot().to_image_content()
        self.assertEqual(result.mimeType, "image/jpeg")
        path = Path(capture.call_args.args[0][-1])
        self.assertEqual(path.suffix, ".jpg")
        self.assertFalse(path.parent.exists())

    @patch("server.subprocess.run")
    def test_failure_releases_camera(self, capture):
        capture.side_effect = [subprocess.TimeoutExpired("fswebcam", 15),
                               subprocess.CompletedProcess([], 1, b"", b"busy"),
                               subprocess.CompletedProcess([], 0, b"", b"no frame")]
        for expected in ("timed out", "busy", "no frame"):
            with self.assertRaisesRegex(RuntimeError, expected):
                server.camera_snapshot()
            self.assertFalse(server.camera.locked())
            self.assertFalse(Path(capture.call_args.args[0][-1]).parent.exists())

    @patch("server.subprocess.run")
    def test_truncated(self, capture):
        def save(args, **kwargs):
            Path(args[-1]).write_bytes(b"\xff\xd8")
            return subprocess.CompletedProcess(args, 0, b"", b"")
        capture.side_effect = save
        with self.assertRaisesRegex(RuntimeError, "2 bytes"):
            server.camera_snapshot()
