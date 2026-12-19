import os
import unittest
from itertools import count
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, call, patch
import head_control as head


class HeadTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.gate = folder / ".head-enabled"
        self.enterContext(patch.object(head, "GATE", self.gate))
        self.boot = folder / "boot_id"
        self.boot.write_text("12345678-1234-1234-1234-123456789abc\n")
        self.enterContext(patch.object(head, "BOOT_ID", self.boot))
        self.gate.touch()
        os.utime(self.gate, (100, 100))
        self.enterContext(patch.object(head.time, "time", return_value=101))
        self.enterContext(patch.object(head, "last_write", float("-inf")))
        fake = MagicMock()
        self.enterContext(patch.dict("sys.modules", {"smbus2": fake}))
        self.bus = fake.SMBus
        self.write = fake.SMBus.return_value.__enter__.return_value.write_i2c_block_data

    def test_disabled(self):
        for timestamp in (-199, 102):
            os.utime(self.gate, (timestamp, timestamp))
            with self.assertRaises(RuntimeError):
                head.move("pan", 120)
        self.gate.unlink()
        with self.assertRaises(RuntimeError):
            head.move("tilt", 60)
        self.bus.assert_not_called()

    def test_stay_can_be_disabled_without_moving(self):
        with patch("builtins.print") as output:
            head.main(["stay"])
            output.assert_called_with("Head mode:", "stay")
            os.utime(self.gate, (-500, -500))
            head.main(["status"])
            output.assert_called_with("Head mode:", "stay")
            self.bus.assert_not_called()
            head.move("tilt", 40)
            head.main(["off"])
            head.main(["off"])
            output.assert_called_with("Head mode:", "off")
        with self.assertRaisesRegex(RuntimeError, "disabled"):
            head.move("tilt", 25)
        self.write.assert_called_once_with(0x2B, 2, [2, 40])

    def test_stay_requires_same_boot(self):
        head.stay()
        self.boot.write_text("87654321-1234-1234-1234-123456789abc\n")
        self.assertFalse(head.enabled())
        self.boot.write_text("bad")
        self.assertFalse(head.enabled())
        self.boot.unlink()
        self.assertFalse(head.enabled())
        self.bus.assert_not_called()

    def test_bad_marker_never_enables(self):
        self.gate.write_bytes(b"stay\n")
        self.assertFalse(head.enabled())
        self.gate.unlink()
        self.gate.symlink_to(self.boot)
        self.assertFalse(head.enabled())
        self.gate.unlink()
        os.mkfifo(self.gate)
        self.assertFalse(head.enabled())
        self.bus.assert_not_called()

    def test_removing_marker_cancels_stay_and_touch_is_timed(self):
        head.stay()
        self.gate.unlink()
        self.assertFalse(head.enabled())
        self.gate.touch()
        os.utime(self.gate, (100, 100))
        self.assertEqual(head.mode(), "timed")
        with patch.object(head.time, "time", return_value=400):
            self.assertFalse(head.enabled())

    def test_stay_preserves_bounds_and_cooldown(self):
        head.stay()
        with self.assertRaises(ValueError):
            head.move("tilt", 65)
        with patch.object(head.time, "monotonic", return_value=10):
            head.move("pan", 120)
            with self.assertRaisesRegex(RuntimeError, "one second"):
                head.move("pan", 90)
        self.write.assert_called_once_with(0x2B, 2, [1, 120])

    def test_bounds(self):
        for args in [("pan", 55), ("pan", 125), ("pan", 91), ("motor", 90),
                     ("tilt", 10), ("tilt", 65), ("tilt", 59), ("tilt", 90),
                     ("pan", 60.0), ("tilt", "45"), ("pan", True)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                head.move(*args)
        self.bus.assert_not_called()

    def test_all_targets_use_factory_channels(self):
        expected = []
        with patch.object(head.time, "monotonic", side_effect=count()):
            for axis, channel, targets in (("pan", 1, range(60, 121, 5)),
                                           ("tilt", 2, range(15, 61, 5))):
                for angle in targets:
                    head.move(axis, angle)
                    expected.append(call(0x2B, 0x02, [channel, angle]))
        self.assertEqual(self.write.call_args_list, expected)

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
        with patch.object(head.time, "sleep"), patch.object(head.time, "monotonic", side_effect=[1, 3]):
            head.home()
        self.assertEqual(self.write.call_args_list, [
            call(43, 2, [1, 90]), call(43, 2, [2, 25])])

    def test_home_cancel(self):
        with patch.object(head.time, "sleep"), patch.object(head, "enabled", side_effect=[True, False]):
            with self.assertRaises(RuntimeError):
                head.home()
        self.write.assert_called_once_with(43, 2, [1, 90])
