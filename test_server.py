import subprocess
from pathlib import Path
import unittest
from unittest.mock import patch
import server
import head_control


class CameraTests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery(self):
        tools = await server.server.list_tools()
        self.assertCountEqual([t.name for t in tools], [
            "head_probe", "controller_key_test", "camera_snapshot", "camera_head",
            "stage_update", "update_status", "drive_status", "drive_step", "drive_stop"])
        step = next(t for t in tools if t.name == "drive_step")
        self.assertCountEqual(step.inputSchema["properties"], ["direction", "step_id"])
        self.assertCountEqual(step.inputSchema["properties"]["direction"]["enum"],
                              ["forward", "reverse", "turn_left", "turn_right"])
        for t in tools:
            if t.name in ("camera_head", "head_probe"):
                self.assertIn(head_control.TARGETS, t.description)

    async def test_remote_targets(self):
        with patch("head_control.enabled", return_value=True), \
             patch("head_control.last_write", float("-inf")), \
             patch("head_control.write_servo") as write:
            await server.server.call_tool("camera_head", {"axis": "pan", "angle": 120})
            write.assert_called_once_with(1, 120)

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
