"""Supervised Raspbot V2 pulses. Only the local foreground program can arm."""
import argparse
import asyncio
import json
import os
import secrets
import signal
import socket
import struct
import subprocess
import sys
import time
from typing import Literal

import updater

Direction = Literal["forward", "reverse", "turn_left", "turn_right"]
# Factory McLumk_Wheel_Sports order: left front, left rear, right front, right rear.
SIGNS = {
    "forward": (1, 1, 1, 1),
    "reverse": (-1, -1, -1, -1),
    "turn_left": (-1, -1, 1, 1),
    "turn_right": (1, 1, -1, -1),
}
POWER = 50  # Controller units out of 255, not a measured speed.
PULSE_MS = 180
POLL_SECONDS = 0.01
ARM_SECONDS = 90
TICKET_SECONDS = 20
COOLDOWN = 2.0
ADDRESS = 0x2B
# Linux abstract socket. The kernel removes it on exit, even after a crash.
SOCKET = f"\0ava-avatar-drive-v1-{os.getuid()}"


def write(bus, motor, speed):
    bus.write_i2c_block_data(ADDRESS, 0x01, [motor, int(speed < 0), abs(speed)])


def stop_all(bus):
    """Try every channel twice, even on a partial bus failure."""
    failed = set()
    for _ in range(2):
        for motor in range(4):
            try:
                write(bus, motor, 0)
            except OSError:
                failed.add(motor)
    if failed:
        raise OSError(f"Stop uncertain for motor IDs {sorted(failed)}. Cut motor power.")


def key_pressed(bus):
    # An unexpected response must inhibit motion too.
    return bus.read_i2c_block_data(ADDRESS, 0x0D, 1) != [0]


def foreground():
    """The supervising terminal must still own this process group."""
    try:
        return sys.stdin.isatty() and os.tcgetpgrp(sys.stdin.fileno()) == os.getpgrp()
    except (OSError, ValueError):
        return False


def check_operator():
    """Only arm in a foreground terminal, with the factory controller stopped."""
    if not foreground():
        raise RuntimeError("Start the guard in a foreground terminal on the Pi.")
    factory = subprocess.run(["pgrep", "-f", r"(^|[ /])raspbot[.]pyc( |$)"],
                             capture_output=True, timeout=2)
    if factory.returncode != 1:
        raise RuntimeError("Cannot confirm raspbot.pyc is stopped. Check the factory app.")


class Guard:
    """Run on the Pi independently of MCP. No queued moves or automatic restarts."""

    def __init__(self, bus, mode, *, stay=False):
        if mode not in ("bench", "floor"):
            raise ValueError("Unknown drive mode")
        if stay and mode != "floor":
            raise ValueError("--stay is only available in floor mode")
        self.bus = bus
        self.mode = mode
        self.directions = ("forward",) if mode == "bench" else tuple(SIGNS)
        self.stay = stay
        self.remaining = None if stay else (1 if mode == "bench" else 3)
        self.expires = float("inf") if stay else time.monotonic() + ARM_SECONDS
        self.done = asyncio.Event()
        self.busy = False
        self.ready_at = 0.0
        self.ticket = None
        self.valid_until = 0.0

    def active(self):
        if time.monotonic() >= self.expires or (self.stay and not foreground()):
            self.done.set()
        return not self.done.is_set()

    def status(self):
        if not self.active():
            return {"state": "off"}
        now = time.monotonic()
        if self.busy or now < self.ready_at:
            return {"state": "moving" if self.busy else "cooldown"}
        if not self.ticket or now >= self.valid_until:
            self.ticket = "step-" + secrets.token_hex(8)
            self.valid_until = min(self.expires, now + TICKET_SECONDS)
        return {"state": "ready", "mode": self.mode, "directions": self.directions,
                "persistent": self.stay, "steps_left": self.remaining, "step_id": self.ticket,
                "valid_for_s": round(self.valid_until - now, 2), "pulse_ms": PULSE_MS,
                "power": POWER}

    async def step(self, direction, ticket, reader, *, sent_at=None):
        now = time.monotonic()
        if (not self.active() or self.busy or now < self.ready_at
                or self.remaining == 0 or direction not in self.directions
                or not self.ticket or ticket != self.ticket
                or (sent_at is not None and not 0 <= now - sent_at < 0.25)
                or now + PULSE_MS / 1000 >= min(self.valid_until, self.expires)):
            return {"state": "rejected", "motion_sent": False}

        # Claim before yielding. Delayed requests cannot trigger another pulse.
        self.busy = True
        self.ticket = None
        if self.remaining is not None:
            self.remaining -= 1
        reason = "guard_stopped"
        started = 0
        try:
            stop_all(self.bus)
            # The budget includes the initial stop and KEY1 checks. A slow bus
            # must not cause a delayed start after the client gives up.
            deadline = now + PULSE_MS / 1000
            while self.active():
                if reader.at_eof() or reader.exception():
                    reason = "client_disconnected"
                    break
                # A released KEY1 read can straddle the deadline. Stop as soon
                # as the timer is due, whether a read or a sleep just finished.
                if time.monotonic() < deadline and key_pressed(self.bus):
                    reason = "key1_pressed_or_invalid"
                    break
                left = deadline - time.monotonic()
                if left <= 0:
                    if started < 4:
                        reason = "incomplete_start"
                    elif left < -POLL_SECONDS:
                        reason = "timer_overrun"
                    elif self.active():
                        reason = None
                    break
                if started < 4:
                    write(self.bus, started, POWER * SIGNS[direction][started])
                    started += 1
                else:
                    await asyncio.sleep(min(POLL_SECONDS, left))
        finally:
            # No network, camera, or subsequent MCP call in the stopping path.
            try:
                stop_all(self.bus)
            except OSError:
                self.done.set()
                raise
            finally:
                self.busy = False
                self.ready_at = time.monotonic() + COOLDOWN
                if reason is not None or self.remaining == 0:
                    self.done.set()
        result = {"state": "completed" if reason is None else "interrupted",
                  "direction": direction, "nonzero_writes": started,
                  "stop_writes": "sent", "motion_verified": False}
        if reason is not None:
            result["reason"] = reason
        return result

    async def handle(self, reader, writer):
        try:
            check_peer(writer)
            req = json.loads(await asyncio.wait_for(reader.readline(), 1))
            if req == {"op": "stop"}:
                self.done.set()
                stop_all(self.bus)
                result = {"state": "off", "stop_writes": "sent", "motion_verified": False}
            elif req == {"op": "status"}:
                result = self.status()
            elif (isinstance(req, dict) and set(req) == {"op", "direction", "step_id", "sent_at"}
                  and req["op"] == "step" and type(req["sent_at"]) is float):
                result = await self.step(req["direction"], req["step_id"], reader,
                                         sent_at=req["sent_at"])
                if not self.busy:
                    print(result, file=sys.stderr, flush=True)
            else:
                result = {"state": "rejected"}
            writer.write(json.dumps(result).encode() + b"\n")
            await writer.drain()
        except (OSError, ValueError, asyncio.TimeoutError) as exc:
            self.done.set()
            if not self.busy:
                print(f"Drive disabled. Check wheels and cut power if necessary. {exc}",
                      file=sys.stderr, flush=True)
        finally:
            writer.close()

    async def serve(self):
        loop = asyncio.get_running_loop()
        # Ctrl-Z must disarm too. Suspending the timer could leave a motor on.
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGTSTP):
            loop.add_signal_handler(sig, self.done.set)
        try:
            stop_all(self.bus)
            if key_pressed(self.bus):
                raise RuntimeError("KEY1 pressed or unreadable. Drive disabled.")
            async with await asyncio.start_unix_server(self.handle, SOCKET, limit=512):
                duration = "until stopped" if self.stay else f"for {ARM_SECONDS}s"
                print(f"Ready for {self.mode} mode {duration}. Ctrl+C or KEY1 to stop.",
                      file=sys.stderr, flush=True)
                while self.active():
                    if not self.busy and key_pressed(self.bus):
                        break
                    await asyncio.sleep(0.05)
        finally:
            self.done.set()
            stop_all(self.bus)


def check_peer(writer):
    sock = writer.get_extra_info("socket")
    _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    if uid != os.getuid():
        raise PermissionError("Drive control requires the same local user")


async def request(op, **params):
    """MCP client for the local guard. Never starts a guard or replays a step."""
    sent = False
    try:
        async with asyncio.timeout(0.75):
            reader, writer = await asyncio.open_unix_connection(SOCKET, limit=1024)
            try:
                check_peer(writer)
                if op == "step":
                    params["sent_at"] = time.monotonic()
                writer.write(json.dumps(dict(op=op, **params)).encode() + b"\n")
                sent = True
                await writer.drain()
                return json.loads(await reader.readline())
            finally:
                writer.close()
    except (OSError, ValueError, asyncio.TimeoutError) as exc:
        if sent and op == "step":
            # Second, independent stop path if the local guard is lost mid-pulse.
            await asyncio.to_thread(emergency_stop)
            raise RuntimeError("Step result unknown. Backup zeros sent. Check wheels.") from exc
        if op != "stop":
            if isinstance(exc, (FileNotFoundError, ConnectionRefusedError)):
                return {"state": "off"}
            raise RuntimeError("Drive result unknown. Check wheels. Do not retry.") from exc
    # A stop is allowed even if the guard is absent or has failed.
    return await asyncio.to_thread(emergency_stop)


def emergency_stop():
    from smbus2 import SMBus
    with SMBus(1) as bus:
        stop_all(bus)
    return {"state": "guard_unconfirmed", "stop_writes": "sent", "motion_verified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("bench", "floor", "stop"))
    parser.add_argument("--stay", action="store_true",
                        help="Keep supervised floor mode armed until stopped. Each pulse is 180 ms.")
    args = parser.parse_args()
    if args.stay and args.mode != "floor":
        parser.error("--stay requires floor mode")
    if args.mode == "stop":
        print(asyncio.run(request("stop")))
        return
    check_operator()
    from smbus2 import SMBus
    # Exclude software changes and other sessions while this guard owns the motors.
    with updater.exclusive(), SMBus(1) as bus:
        asyncio.run(Guard(bus, args.mode, stay=args.stay).serve())


if __name__ == "__main__":
    main()
