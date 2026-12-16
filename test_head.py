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
            head.move("tilt", 25)
        self.bus.assert_not_called()

    def test_bounds(self):
        for args in [("pan", 0), ("tilt", 110), ("pan", 91), ("motor", 90), ("pan", 25), ("tilt", 85), ("tilt", 90), ("tilt", 95)]:
            with self.assertRaises(ValueError):
                head.move(*args)
        self.bus.assert_not_called()

    def test_pan_and_cooldown(self):
        with patch.object(head.time, "monotonic", return_value=10):
            head.move("pan", 85)
            with self.assertRaises(RuntimeError):
                head.move("tilt", 30)
        self.bus.assert_called_once_with(1)
        self.write.assert_called_once_with(0x2B, 2, [1, 85])

    def test_tilt_failure(self):
        self.write.side_effect = OSError("bus error")
        with self.assertRaises(OSError):
            head.move("tilt", 30)
        self.write.assert_called_once_with(0x2B, 2, [2, 30])

    def test_factory_home(self):
        from unittest.mock import call
        with patch.object(head.time, "sleep"), patch.object(head.time, "monotonic", side_effect=[1, 3]):
            head.home()
        self.assertEqual(self.write.call_args_list, [
            call(43, 2, [1, 90]), call(43, 2, [2, 25])])

    def test_home_cancel(self):
        with patch.object(head.time, "sleep"), patch.object(head, "enabled", side_effect=[True, False]):
            with self.assertRaises(RuntimeError):
                head.home()
        self.write.assert_called_once_with(43, 2, [1, 90])
