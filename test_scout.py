import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, AsyncMock, Mock, MagicMock
import uuid
import scout
import drive


class Bus:
    key = 0
    def __init__(self):
        self.writes = []
        self.switch = []
        self.mm = 1200

    def write_i2c_block_data(self, addr, reg, payload):
        assert addr == 0x2B
        if reg == 7:
            assert payload in ([1], [0])
            self.switch.append(payload[0])
            return
        assert reg == 1
        self.writes.append(payload)

    def read_i2c_block_data(self, addr, reg, n):
        return [{13: self.key, 26: self.mm & 255, 27: self.mm >> 8}[reg]]


class Tests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bus = Bus()
        self.g = scout.Scout(self.bus)
        self.enterContext(patch.object(asyncio, "start_unix_server",
                                      new=AsyncMock(return_value=MagicMock())))
        self.enterContext(patch.object(drive, "SOCKET", "\0test-" + uuid.uuid4().hex))
        self.enterContext(patch.object(drive, "foreground", return_value=True))
        self.enterContext(patch.object(scout.head, "enabled", return_value=False))
        self.pan = self.enterContext(patch.object(scout.head, "_move"))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_range(self):
        self.assertEqual(scout.distance(self.bus), 1200)
        for mm in (0, 65535):
            self.bus.mm = mm
            with self.assertRaises(RuntimeError):
                scout.distance(self.bus)
        with self.assertRaises(RuntimeError):
            scout.choose([600, 700, 600])

    async def simulate(self, gaps):
        readings = iter([300, 1200] + gaps)
        async def quick(seconds):
            await asyncio.sleep(0)
            self.g.check()
        async def sample():
            return [next(readings)] * 3
        self.g.pause = quick
        self.g.sample = sample
        with patch.object(drive, "COOLDOWN", 0):
            await self.g.run("survey", self.folder, lambda: b"test")

    async def test_limit(self):
        await self.simulate([1200, 700, 1100])
        self.assertEqual(len(list(self.folder.iterdir())), 9)
        self.assertEqual([v[2] for v in self.bus.writes if v[2]], [50]*12)
        self.assertEqual(self.bus.switch, [1, 0])
        self.assertTrue(all(x[2] == 0 for x in self.bus.writes[-8:]))
        self.assertEqual(scout.choose([700]*3), "turn_right")

    async def test_block(self):
        await self.simulate([450])
        self.assertFalse(any(x[2] for x in self.bus.writes))

    async def test_key(self):
        self.bus.key = 1
        with self.assertRaises(ExceptionGroup):
            await self.simulate([])
        self.pan.assert_not_called()
        self.assertFalse(any(x[2] for x in self.bus.writes))

    async def test_scan(self):
        async def quick(seconds):
            self.g.check()
        self.g.pause = quick
        await self.g.run("scan", self.folder, lambda: b"test")
        self.assertEqual(self.pan.call_count, 3)
        self.assertFalse(any(x[2] for x in self.bus.writes))

    async def test_stop(self):
        task = asyncio.create_task(self.simulate([1200]))
        async with asyncio.timeout(2):
            while not any(x[2] for x in self.bus.writes):
                await asyncio.sleep(.002)
            reader = asyncio.StreamReader()
            reader.feed_data(b'{"op":"stop"}\n')
            writer = Mock(drain=AsyncMock())
            with patch.object(drive, "check_peer"):
                await self.g.handle(reader, writer)
            self.assertTrue(self.g.done.is_set())
            await task
        self.assertTrue(all(x[2] == 0 for x in self.bus.writes[-8:]))
        self.assertEqual(self.g.remaining, 2)

    async def test_range_startup(self):
        self.bus.mm = 238
        self.g.pause = AsyncMock()
        with patch("builtins.print") as output:
            await self.g.run("range", None, None)
        self.assertEqual(self.g.pause.await_args_list[0].args, (1.0,))
        output.assert_any_call("Front (mm)", [238]*3, flush=True)
        self.assertEqual(self.bus.switch, [1, 0])
        self.assertFalse(any(x[2] for x in self.bus.writes))

    async def test_bad_range_aborts_survey(self):
        self.bus.mm = 0
        self.g.pause = AsyncMock()
        with self.assertRaises(ExceptionGroup) as error:
            await self.g.run("survey", None, None)
        self.assertIn("outside", str(error.exception.exceptions[0]))
        self.assertEqual(self.bus.switch, [1, 0])
        self.assertFalse(any(x[2] for x in self.bus.writes))

    async def test_range_recovers_after_4658(self):
        self.g.pause = AsyncMock()
        sequence = iter([153, 4658, 221] + [1200] * 42)
        def sample(bus):
            bus.mm = next(sequence)
            return original(bus)
        original = scout.distance
        with patch.object(scout, "distance", side_effect=sample) as sensor, patch("builtins.print") as out:
            await self.g.run("range", None, None)
        self.assertEqual(sensor.call_count, 45)
        out.assert_any_call("Front (mm)", [153, "INVALID: Ultrasonic reading outside 30–3500 mm: 4658 mm", 221], flush=True)
        out.assert_any_call("Front (mm)", [1200]*3, flush=True)
        self.assertFalse(any(x[2] for x in self.bus.writes))
        self.assertEqual(self.bus.switch, [1, 0])

    async def test_range_does_not_hide_bus_faults(self):
        self.g.pause = AsyncMock()
        with patch.object(scout, "distance", side_effect=OSError("bus fault")):
            with self.assertRaises(ExceptionGroup) as error:
                await self.g.run("range", None, None)
        self.assertIsInstance(error.exception.exceptions[0], OSError)
        self.assertEqual(self.bus.switch, [1, 0])

    async def test_survey_rejects_4658(self):
        self.g.pause = AsyncMock()
        self.bus.mm = 4658
        with self.assertRaises(ExceptionGroup) as error:
            await self.g.run("survey", None, None)
        self.assertIsInstance(error.exception.exceptions[0], scout.InvalidEcho)
        self.assertFalse(any(x[2] for x in self.bus.writes))

    def test_torn_range(self):
        self.bus.read_i2c_block_data = Mock(side_effect=[[0], [238], [1]])
        with self.assertRaisesRegex(RuntimeError, "high byte changed"):
            scout.distance(self.bus)


class LocalHeadTests(unittest.TestCase):
    def test_local_permission_does_not_enable_remote(self):
        with patch.object(scout.head, "enabled", return_value=False), \
             patch.object(scout.head, "last_write", float("-inf")), \
             patch.object(scout.head, "write_servo") as servo:
            with self.assertRaises(ValueError):
                scout.head._move("pan", 180, lambda: True)
            with self.assertRaises(RuntimeError):
                scout.head._move("pan", 70, lambda: False)
            scout.head._move("pan", 70, lambda: True)
            with self.assertRaisesRegex(RuntimeError, "Wait one second"):
                scout.head._move("pan", 90, lambda: True)
            with self.assertRaisesRegex(RuntimeError, "Head disabled"):
                scout.head.move("pan", 90)
            servo.assert_called_once_with(1, 70)
