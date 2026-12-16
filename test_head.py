import unittest
from unittest.mock import MagicMock, patch
import head_control as head


class HeadTests(unittest.TestCase):
    def setUp(self):
        self.gate = self.enterContext(patch.object(head, "GATE"))
        self.gate.stat.return_value.st_mtime = 100
        self.enterContext(patch.object(head.time, "time", return_value=101))
        self.enterContext(patch.object(head, "last_write", float("-inf")))
        fake = MagicMock()
        self.enterContext(patch.dict("sys.modules", {"smbus2": fake}))
        self.bus = fake.SMBus
        self.write = fake.SMBus.return_value.__enter__.return_value.write_i2c_block_data

    def test_disabled(self):
        for timestamp in (-200, 102):
            self.gate.stat.return_value.st_mtime = timestamp
            with self.assertRaises(RuntimeError):
                head.move("pan", 90)
        self.gate.stat.side_effect = FileNotFoundError
        with self.assertRaises(RuntimeError):
            head.move("tilt", 90)
        self.bus.assert_not_called()

    def test_bounds(self):
        for args in [("pan", 0), ("tilt", 110), ("pan", 91), ("motor", 90)]:
            with self.assertRaises(ValueError):
                head.move(*args)
        self.bus.assert_not_called()

    def test_pan_and_cooldown(self):
        with patch.object(head.time, "monotonic", return_value=10):
            head.move("pan", 85)
            with self.assertRaises(RuntimeError):
                head.move("tilt", 95)
        self.bus.assert_called_once_with(1)
        self.write.assert_called_once_with(0x2B, 2, [1, 85])

    def test_tilt_failure(self):
        self.write.side_effect = OSError("bus error")
        with self.assertRaises(OSError):
            head.move("tilt", 95)
        self.write.assert_called_once_with(0x2B, 2, [2, 95])
