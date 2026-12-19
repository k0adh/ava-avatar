"""All wheel tests use fake I2C and isolated sockets. Never contact the live guard."""
import asyncio
from contextlib import asynccontextmanager
import json
import os
import signal
import socket
import time
import unittest
from unittest.mock import patch

import drive
import server


@asynccontextmanager
async def listener(handler):
    """Run a private listener on the Pi, or paired streams on restricted CI."""
    try:
        local = await asyncio.start_unix_server(handler, drive.SOCKET, limit=512)
    except PermissionError:
        tasks = []

        async def connect(address, limit):
            assert address == drive.SOCKET
            client, guard = socket.socketpair()
            streams = await asyncio.open_connection(sock=guard, limit=512)
            tasks.append(asyncio.create_task(handler(*streams)))
            return await asyncio.open_connection(sock=client, limit=limit)

        with patch("asyncio.open_unix_connection", side_effect=connect):
            yield
        await asyncio.gather(*tasks)
    else:
        async with local:
            yield


class Bus:
    def __init__(self):
        self.writes = []
        self.key = [0]
        self.fail_start = None
        self.fail_stop = None
        self.first_speed = asyncio.Event()

    def read_i2c_block_data(self, addr, reg, length):
        assert (addr, reg, length) == (0x2B, 0x0D, 1)
        if isinstance(self.key, Exception):
            raise self.key
        return self.key

    def write_i2c_block_data(self, addr, reg, data):
        assert (addr, reg) == (0x2B, 1)
        motor, direction, speed = data
        self.writes.append((motor, direction, speed))
        if speed:
            self.first_speed.set()
        if motor == (self.fail_start if speed else self.fail_stop):
            raise OSError("simulated bus failure")

    def starts(self):
        return [entry for entry in self.writes if entry[2]]


class WheelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bus = Bus()
        self.reader = asyncio.StreamReader()
        self.guard = drive.Guard(self.bus, "bench")
        self.enterContext(patch.object(drive, "SOCKET",
                                     f"\0ava-test-{os.getpid()}-{id(self)}"))
        self.backup = self.enterContext(patch.object(drive, "emergency_stop",
                                                  return_value={"stop_writes": "sent"}))

    def stopped(self):
        self.assertEqual(self.bus.writes[-8:], [(m, 0, 0) for m in range(4)] * 2)

    def step(self, direction="forward"):
        return self.guard.step(direction, self.guard.status()["step_id"], self.reader)

    async def test_arm_requires_foreground_and_no_factory_controller(self):
        with patch("drive.sys.stdin") as stdin, patch("drive.os.tcgetpgrp") as fg, \
                patch("drive.subprocess.run") as pgrep:
            stdin.isatty.return_value = False
            with self.assertRaisesRegex(RuntimeError, "foreground"):
                drive.check_operator()
            stdin.isatty.return_value = True
            fg.return_value = os.getpgrp() + 1
            with self.assertRaisesRegex(RuntimeError, "foreground"):
                drive.check_operator()
            fg.return_value = os.getpgrp()
            for status in (0, 2):
                pgrep.return_value.returncode = status
                with self.assertRaisesRegex(RuntimeError, "factory"):
                    drive.check_operator()
            pgrep.return_value.returncode = 1
            drive.check_operator()
        self.assertFalse(self.bus.writes)

    async def test_absent_guard_cannot_move(self):
        self.enterContext(patch("asyncio.open_unix_connection", side_effect=ConnectionRefusedError))
        self.assertEqual(await server.drive_status(), {"state": "off"})
        self.assertEqual(await server.drive_step("forward", "bogus"), {"state": "off"})
        self.backup.assert_not_called()
        await server.drive_stop()
        self.backup.assert_called_once_with()

    async def test_stop_skips_busy_camera(self):
        with server.hardware():
            with self.assertRaisesRegex(RuntimeError, "busy"):
                await server.drive_step("forward", "bogus")
            await server.drive_stop()
        self.backup.assert_called_once_with()

    async def test_bench_single_forward(self):
        for direction in ("reverse", "turn_left", "turn_right", "raw"):
            self.assertEqual((await self.step(direction))["state"], "rejected")
        self.assertFalse(self.bus.writes)
        ticket = self.guard.status()["step_id"]
        result = await self.step()
        self.assertEqual(result["state"], "completed")
        self.assertFalse(result["motion_verified"])
        self.assertEqual(self.bus.starts(), [(m, 0, 50) for m in range(4)])
        self.assertEqual(self.guard.status()["state"], "off")
        self.assertFalse((await self.guard.step("forward", ticket, self.reader))["motion_sent"])
        self.stopped()

    async def test_expired_or_invalid_authority(self):
        ticket = self.guard.status()["step_id"]
        for delay in (0.5, -1):
            result = await self.guard.step("forward", ticket, self.reader,
                                           sent_at=time.monotonic() - delay)
            self.assertFalse(result["motion_sent"])
        for invalid in (None, "", "bogus"):
            self.assertFalse((await self.guard.step("forward", invalid, self.reader))["motion_sent"])
        self.guard.valid_until = time.monotonic() - 1
        self.assertFalse((await self.guard.step("forward", ticket, self.reader))["motion_sent"])
        self.assertNotEqual(self.guard.status()["step_id"], ticket)
        self.guard.expires = time.monotonic() - 1
        self.assertEqual(self.guard.status()["state"], "off")
        self.assertFalse(self.bus.writes)

    async def test_floor_mapping_and_budget(self):
        self.guard = drive.Guard(self.bus, "floor")
        for direction, bits in (("reverse", (1, 1, 1, 1)), ("turn_left", (1, 1, 0, 0)),
                                ("turn_right", (0, 0, 1, 1))):
            ticket = self.guard.status()["step_id"]
            result = await self.step(direction)
            self.assertEqual(result["state"], "completed")
            self.assertEqual(self.bus.starts()[-4:], [(m, bit, 50) for m, bit in enumerate(bits)])
            self.stopped()
            if self.guard.remaining:
                self.assertEqual(self.guard.status()["state"], "cooldown")
                self.guard.ready_at = 0
                self.assertNotEqual(self.guard.status()["step_id"], ticket)
                replay = await self.guard.step(direction, ticket, self.reader)
                self.assertFalse(replay["motion_sent"])
        self.assertEqual(self.guard.status()["state"], "off")
        self.assertEqual(len(self.bus.starts()), 12)

    async def test_stay_has_no_session_budget_but_tickets_still_expire(self):
        self.enterContext(patch("drive.foreground", return_value=True))
        elapsed = 0
        clock = self.enterContext(patch.object(drive, "time"))
        clock.monotonic.side_effect = lambda: time.monotonic() + elapsed
        self.guard = drive.Guard(self.bus, "floor", stay=True)
        stale = self.guard.status()["step_id"]
        elapsed += 3600
        refused = await self.guard.step("forward", stale, self.reader)
        self.assertFalse(refused["motion_sent"])
        self.assertFalse(self.bus.writes)
        for direction in ("forward", "turn_left", "reverse", "turn_right"):
            ready = self.guard.status()
            json.dumps(ready, allow_nan=False)
            self.assertTrue(ready["persistent"])
            self.assertIsNone(ready["steps_left"])
            self.assertLessEqual(ready["valid_for_s"], 20)
            ticket = ready["step_id"]
            result = await self.guard.step(direction, ticket, self.reader)
            self.assertEqual(result["state"], "completed")
            self.stopped()
            self.assertEqual(self.guard.status()["state"], "cooldown")
            elapsed += drive.COOLDOWN + 1
            self.assertNotEqual(self.guard.status()["step_id"], ticket)
            self.assertFalse((await self.guard.step(direction, ticket, self.reader))["motion_sent"])
        self.assertEqual(len(self.bus.starts()), 16)
        self.assertEqual(self.guard.status()["state"], "ready")

    async def test_stay_only_valid_for_floor(self):
        with self.assertRaises(ValueError):
            drive.Guard(self.bus, "bench", stay=True)
        self.assertFalse(self.guard.status()["persistent"])
        self.assertFalse(drive.Guard(self.bus, "floor").status()["persistent"])

    async def test_key_read_at_pulse_deadline(self):
        # Simulate a Pi that wakes just before the deadline. The final KEY1
        # sample completes just after it, with either a pressed or released key.
        for pressed, delay, expected in ((False, 0.0005, None),
                                         (True, 0.0005, "key1_pressed_or_invalid"),
                                         (False, 0.04, "timer_overrun")):
            self.bus = Bus()
            now = 0.0
            poll_at = drive.PULSE_MS / 1000 - 0.00025

            async def wake_early(seconds):
                nonlocal now
                now = min(now + seconds, poll_at)

            def key(bus):
                nonlocal now
                if now >= poll_at:
                    now += delay
                    return pressed
                return False

            with self.subTest(pressed=pressed, delay=delay), \
                    patch("drive.foreground", return_value=True), \
                    patch("drive.time") as clock, patch("drive.key_pressed", key), \
                    patch("asyncio.sleep", wake_early):
                clock.monotonic.side_effect = lambda: now
                self.guard = drive.Guard(self.bus, "floor", stay=True)
                result = await self.step()
                self.assertEqual(result["nonzero_writes"], 4)
                self.assertEqual(result.get("reason"), expected)
                self.assertEqual(result["state"], "interrupted" if expected else "completed")
                self.assertEqual(self.guard.done.is_set(), bool(expected))
                self.stopped()

    async def test_slow_preflight_prevents_late_start(self):
        self.guard = drive.Guard(self.bus, "floor")
        with patch("drive.time") as clock:
            clock.monotonic.return_value = time.monotonic()

            def slow_key(bus):
                clock.monotonic.return_value += 0.2
                return False

            with patch("drive.key_pressed", slow_key):
                result = await self.step()
        self.assertEqual(result["reason"], "incomplete_start")
        self.assertTrue(self.guard.done.is_set())
        self.assertFalse(self.bus.starts())
        self.stopped()

    async def test_stay_losing_terminal_disarms_even_with_unused_ticket(self):
        foreground = self.enterContext(patch("drive.foreground", return_value=True))
        self.guard = drive.Guard(self.bus, "floor", stay=True)
        ticket = self.guard.status()["step_id"]
        foreground.return_value = False
        self.assertFalse((await self.guard.step("forward", ticket, self.reader))["motion_sent"])
        foreground.return_value = True
        self.assertEqual(self.guard.status()["state"], "off")
        self.assertFalse(self.bus.starts())

    async def test_stay_interrupts_and_disarms_on_fault(self):
        for reason in ("terminal", "key", "disconnect", "bus"):
            with self.subTest(reason=reason), patch("drive.foreground", return_value=True) as fg:
                self.bus = Bus()
                self.reader = asyncio.StreamReader()
                self.guard = drive.Guard(self.bus, "floor", stay=True)
                task = asyncio.create_task(self.step())
                await asyncio.wait_for(self.bus.first_speed.wait(), 1)
                if reason == "terminal":
                    fg.return_value = False
                elif reason == "key":
                    self.bus.key = [1]
                elif reason == "disconnect":
                    self.reader.feed_eof()
                else:
                    self.bus.key = OSError("simulated key read failure")
                if reason == "bus":
                    with self.assertRaises(OSError):
                        await task
                else:
                    self.assertEqual((await task)["state"], "interrupted")
                self.assertTrue(self.guard.done.is_set())
                self.stopped()

    async def test_preflight_key_inhibits(self):
        for key in ([1], [], [2]):
            self.guard = drive.Guard(self.bus, "bench")
            self.bus.key = key
            self.assertEqual((await self.step())["state"], "interrupted")
            self.assertFalse(self.bus.starts())
            self.stopped()

    async def test_key_or_disconnect_during_pulse(self):
        for reason in ("key", "disconnect", "key_error", "cancel"):
            self.bus = Bus()
            self.reader = asyncio.StreamReader()
            self.guard = drive.Guard(self.bus, "floor")
            task = asyncio.create_task(self.step())
            await asyncio.wait_for(self.bus.first_speed.wait(), 1)
            if reason == "key":
                self.bus.key = [1]
            elif reason == "disconnect":
                self.reader.feed_eof()
            elif reason == "key_error":
                self.bus.key = OSError("simulated key failure")
            else:
                task.cancel()
            if reason in ("cancel", "key_error"):
                with self.assertRaises(asyncio.CancelledError if reason == "cancel" else OSError):
                    await task
            else:
                self.assertEqual((await task)["state"], "interrupted")
            self.assertTrue(self.guard.done.is_set())
            self.stopped()

    async def test_partial_start_stops_every_motor(self):
        self.bus.fail_start = 2
        with self.assertRaises(OSError):
            await self.step()
        self.assertEqual(len(self.bus.starts()), 3)
        self.assertTrue(self.guard.done.is_set())
        self.stopped()

    async def test_failed_stop_still_attempts_every_channel(self):
        self.bus.fail_stop = 1
        with self.assertRaisesRegex(OSError, "Stop uncertain"):
            await self.step()
        self.assertFalse(self.bus.starts())
        self.assertTrue(self.guard.done.is_set())
        self.stopped()

    async def test_socket_stop_and_no_queued_step(self):
        async with listener(self.guard.handle):
            ticket = (await server.drive_status())["step_id"]
            task = asyncio.create_task(server.drive_step("forward", ticket))
            await asyncio.wait_for(self.bus.first_speed.wait(), 1)
            overlap = await drive.request("step", direction="forward", step_id=ticket)
            self.assertEqual(overlap["state"], "rejected")
            self.assertEqual((await server.drive_stop())["stop_writes"], "sent")
            self.assertEqual((await task)["state"], "interrupted")
            self.backup.assert_not_called()
            self.assertEqual(len(self.bus.starts()), 4)
            self.stopped()

    async def test_guard_rejects_key_on_startup(self):
        self.bus.key = [1]
        with patch.object(asyncio.get_running_loop(), "add_signal_handler"):
            with self.assertRaisesRegex(RuntimeError, "KEY1"):
                await self.guard.serve()
        self.assertTrue(self.guard.done.is_set())
        self.assertFalse(self.bus.starts())
        self.stopped()

    @asynccontextmanager
    async def running_guard(self):
        # Exercise the real serve loop with isolated streams, even on restricted CI.
        active = asyncio.Event()
        start_server = asyncio.start_unix_server

        @asynccontextmanager
        async def bound(handler):
            with patch("asyncio.start_unix_server", start_server):
                async with listener(handler):
                    active.set()
                    yield

        async def bind(handler, path, *, limit):
            self.assertEqual(path, drive.SOCKET)
            return bound(handler)

        with patch.object(asyncio.get_running_loop(), "add_signal_handler") as add_signal, \
                patch("asyncio.start_unix_server", bind):
            task = asyncio.create_task(self.guard.serve())
            try:
                await asyncio.wait_for(active.wait(), 1)
                yield task, dict(call.args for call in add_signal.call_args_list)
            finally:
                self.guard.done.set()
                await asyncio.wait_for(task, 1)

    async def test_stay_disarms_on_signal_key_or_stop_while_idle(self):
        self.enterContext(patch("drive.foreground", return_value=True))
        for reason in (signal.SIGINT, signal.SIGHUP, signal.SIGTSTP, "KEY1", "stop"):
            with self.subTest(reason=reason):
                self.bus = Bus()
                self.guard = drive.Guard(self.bus, "floor", stay=True)
                async with self.running_guard() as (task, signals):
                    self.assertTrue((await server.drive_status())["persistent"])
                    if reason == "KEY1":
                        self.bus.key = [1]
                    elif reason == "stop":
                        self.assertEqual((await server.drive_stop())["state"], "off")
                    else:
                        signals[reason]()
                    await asyncio.wait_for(task, 1)
                self.assertFalse(self.bus.starts())
                self.stopped()
        self.backup.assert_not_called()

    async def test_foreground_guard_and_tool_round_trip(self):
        async with self.running_guard() as (task, _):
            ticket = (await server.drive_status())["step_id"]
            result = await server.drive_step("forward", ticket)
            self.assertEqual(result["state"], "completed")
            await asyncio.wait_for(task, 1)
        self.assertEqual(len(self.bus.starts()), 4)
        self.assertTrue(self.guard.done.is_set())
        self.stopped()
        self.backup.assert_not_called()

    async def test_lost_guard_sends_backup_zeros(self):
        async def drop(reader, writer):
            await reader.readline()
            writer.close()
        async with listener(drop):
            with self.assertRaisesRegex(RuntimeError, "unknown"):
                await server.drive_step("forward", "example")
            self.backup.assert_called_once_with()
