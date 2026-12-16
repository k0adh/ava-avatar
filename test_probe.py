from io import BytesIO
from random import Random
import unittest
from unittest.mock import patch, MagicMock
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

    def test_key(self):
        mock = MagicMock()
        bus = mock.SMBus.return_value.__enter__.return_value
        bus.read_i2c_block_data.side_effect = [[0],[1]]+[[0]]*48
        with patch.dict("sys.modules",{"smbus2":mock}), patch.object(head_control.time,"sleep"):
            self.assertEqual(server.controller_key_test()["transitions"],2)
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
