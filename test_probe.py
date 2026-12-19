from io import BytesIO
from random import Random
import unittest
from unittest.mock import patch, MagicMock, call
from PIL import Image, ImageChops
import server
import vision
import head_control


def jpeg(im):
    buf = BytesIO()
    im.save(buf, format="JPEG")
    return buf.getvalue()


class Probe(unittest.TestCase):
    def setUp(self):
        self.frame = Image.frombytes("L", (160,90), Random(7).randbytes(14400))

    def test_shift(self):
        shifted = ImageChops.offset(self.frame, -8, 3)
        result = vision.offset(vision.decode(jpeg(self.frame)), vision.decode(jpeg(shifted)))
        self.assertEqual((result["dx_160"],result["dy_90"]), (-8,3))

    def test_large_moves_with_partial_overlap(self):
        for dx, dy in [(80, 0), (-61, 3), (0, -45), (2, 32)]:
            with self.subTest(dx=dx, dy=dy):
                # Crop the old scene at the frame edge rather than wrapping it.
                shifted = Image.new("L", self.frame.size)
                shifted.paste(self.frame, (dx, dy))
                result = vision.offset(vision.decode(jpeg(self.frame)), vision.decode(jpeg(shifted)))
                self.assertEqual(result["scene"], "shifted")
                self.assertEqual((result["dx_160"], result["dy_90"]), (dx, dy))

    def test_repeating_pattern_is_ambiguous(self):
        stripes = Image.new("L", self.frame.size)
        for x in range(0, stripes.width, 8):
            stripes.paste(255, (x, 0, x+4, stripes.height))
        self.assertEqual(vision.offset(stripes, stripes)["scene"], "inconclusive")

    def test_foreground(self):
        after = self.frame.copy()
        after.paste(0,(0,0,40,90))
        self.assertEqual(vision.offset(self.frame,after)["scene"],"no_clear_shift")

    def test_blank(self):
        blank = Image.new("L",(160,90))
        self.assertEqual(vision.offset(blank, blank)["scene"],"inconclusive")

    @patch("server.enabled",return_value=True)
    @patch("server.move")
    @patch("server.capture")
    def test_capture_failure(self, capture, move, gate):
        capture.side_effect = [RuntimeError(), jpeg(self.frame), RuntimeError()]
        with self.assertRaises(RuntimeError):
            server.head_probe("pan",85)
        move.assert_not_called()
        result = server.head_probe("pan",85)
        move.assert_called_once_with("pan",85)
        self.assertEqual(result["write"],"sent")
        self.assertEqual(result["scene"],"unknown")

    @patch("server.enabled",return_value=False)
    @patch("server.capture")
    def test_disabled(self,capture,gate):
        with self.assertRaises(RuntimeError):
            server.head_probe("pan",90)
        capture.assert_not_called()

    def test_invalid_target_never_captures_or_moves(self):
        with patch("server.capture") as capture, patch("server.move") as move:
            for args in [("tilt", 65), ("tilt", 61), ("pan", 45), ("pan", 119)]:
                with self.assertRaises(ValueError):
                    server.head_probe(*args)
            capture.assert_not_called()
            move.assert_not_called()

    def test_expired_during_capture_never_writes(self):
        with patch("server.enabled", return_value=True), \
             patch("server.capture", return_value=jpeg(self.frame)), \
             patch("head_control.enabled", return_value=False), \
             patch("head_control.write_servo") as write:
            with self.assertRaisesRegex(RuntimeError, "disabled"):
                server.head_probe("tilt", 60)
            write.assert_not_called()

    def test_upper_tilt_probe_sends_one_tilt_only(self):
        shifted = Image.new("L", self.frame.size)
        shifted.paste(self.frame, (0, 19))
        with patch("server.enabled", return_value=True), \
             patch("head_control.enabled", return_value=True), \
             patch("head_control.last_write", float("-inf")), \
             patch("server.capture", side_effect=[jpeg(self.frame), jpeg(shifted)]), \
             patch("server.time.sleep"), patch("head_control.write_servo") as write:
            result = server.head_probe("tilt", 60)
        write.assert_called_once_with(2, 60)
        self.assertEqual(result["scene"], "shifted")
        self.assertEqual(result["dy_90"], 19)
        self.assertFalse(result["position_verified"])

    def test_key(self):
        mock = MagicMock()
        bus = mock.SMBus.return_value.__enter__.return_value
        bus.read_i2c_block_data.side_effect = [[0],[1]]+[[0]]*48
        with patch.dict("sys.modules",{"smbus2":mock}), patch.object(head_control.time,"sleep"), \
             patch.object(head_control, "mode", return_value="stay"):
            result = server.controller_key_test()
            self.assertEqual(result["transitions"],2)
            self.assertTrue(result["head_enabled"])
            self.assertEqual(result["head_mode"], "stay")
        bus.write_i2c_block_data.assert_not_called()
        bus.read_i2c_block_data.assert_called_with(0x2b,0x0d,1)

    def test_axis(self):
        import neck_test
        def frame(x):
            return dict(scene="shifted", write="sent", dx_160=x, dy_90=0)
        with patch.object(neck_test.time, "sleep"), patch.object(neck_test, "head_probe") as probe:
            probe.side_effect = [frame(8), frame(-8)]
            self.assertIn("left", neck_test.check_axis("pan"))
            probe.reset_mock()
            probe.side_effect = [dict(scene="unknown", write="sent")]
            with self.assertRaises(RuntimeError):
                neck_test.check_axis("tilt")
            probe.assert_called_once_with("tilt", 30)

    def test_larger_tilt_round_trip(self):
        import neck_test
        with patch.object(neck_test.time, "sleep"), patch.object(neck_test, "head_probe") as probe:
            probe.side_effect = [dict(scene="shifted", write="sent", dx_160=0, dy_90=y)
                                 for y in (32, -32)]
            self.assertIn("up", neck_test.check_axis("tilt", 15))
            self.assertEqual(probe.call_args_list, [call("tilt", 40), call("tilt", 25)])
