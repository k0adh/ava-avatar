"""One supervised Raspbot survey. Run locally with other controllers stopped."""
import argparse
import asyncio
from pathlib import Path
import tempfile
import time

import drive
import head_control as head
import updater


class InvalidEcho(RuntimeError):
    """One unusable reading. Only stationary diagnostics may continue."""


def distance(bus):
    def byte(reg):
        value, = bus.read_i2c_block_data(drive.ADDRESS, reg, 1)
        return value
    high = byte(0x1B)
    mm = high * 256 + byte(0x1A)
    end_high = byte(0x1B)
    if high != end_high:
        raise InvalidEcho(f"Ultrasonic high byte changed during read: {high} to {end_high}")
    if not 30 <= mm <= 3500:
        raise InvalidEcho(f"Ultrasonic reading outside 30–3500 mm: {mm} mm")
    return mm


def choose(samples):
    if len(samples) != 3 or max(samples) - min(samples) > 75:
        raise RuntimeError("Unstable ultrasonic readings")
    gap = min(samples)
    if gap < 500:
        return None
    return "turn_right" if gap < 900 else "forward"


class Scout(drive.Guard):
    def __init__(self, bus):
        super().__init__(bus, "floor")
        self.listening = asyncio.Event()

    def active(self):
        # Guard.serve first polls active after binding the stop socket.
        self.listening.set()
        if not drive.foreground():
            self.done.set()
        return super().active()

    def status(self):
        return {"state": "survey" if self.active() else "off"}

    async def step(self, *args, **kwargs):
        # Remote stop remains available. No competing external moves.
        return {"state": "rejected", "motion_sent": False}

    def check(self):
        if not self.active() or drive.key_pressed(self.bus):
            self.done.set()
            raise RuntimeError("Survey disarmed")

    async def pause(self, seconds):
        try:
            await asyncio.wait_for(self.done.wait(), seconds)
        except TimeoutError:
            pass
        self.check()

    async def sample(self, *, diagnostic=False):
        readings = []
        for _ in range(3):
            await self.pause(.12)
            started = time.monotonic()
            try:
                readings.append(distance(self.bus))
            except InvalidEcho as exc:
                if not diagnostic:
                    raise
                readings.append(f"INVALID: {exc}")
            if time.monotonic() - started > .05:
                raise RuntimeError("Slow sonar read")
        print("Front (mm)", readings, flush=True)
        return readings

    async def sweep(self, folder, index, capture):
        for angle in (70, 110, 90):
            self.check()
            head._move("pan", angle, self.active)
            await self.pause(1.05)
            frame = await asyncio.to_thread(capture)
            self.check()
            (folder / f"{index}-{angle}.jpg").write_bytes(frame)

    async def survey(self, mode, folder, capture):
        await self.listening.wait()
        self.check()
        if mode == "scan":
            await self.sweep(folder, 0, capture)
            return
        try:
            self.bus.write_i2c_block_data(drive.ADDRESS, 0x07, [1])
            await self.pause(1.0)  # Match the on-device sonar bench check.
            if mode == "range":
                for _ in range(15):
                    await self.sample(diagnostic=True)
                return
            # Require a changing, plausible response before permitting movement.
            for label, low, high in (("near", 200, 400), ("far", 1000, 3000)):
                print(f"Present {label} target ({low}-{high} mm). Sampling in 5s.", flush=True)
                await self.pause(5)
                if not all(low <= x <= high for x in await self.sample()):
                    raise RuntimeError("Range check failed")
            print("Clear the entire test area now. Survey starts in 5s.", flush=True)
            await self.pause(5)
            for index in range(3):
                await self.sweep(folder, index, capture)
                direction = choose(await self.sample())
                if direction is None:
                    print("Insufficient front clearance. Ending survey.")
                    return
                self.check()
                status = super().status()
                if status["state"] != "ready":
                    raise RuntimeError("Guard not ready")
                # The foreground survey owns the session locally. Guard.serve
                # handles loss of supervision, stop requests and KEY1.
                result = await super().step(direction, status["step_id"], asyncio.StreamReader(),
                                            sent_at=time.monotonic())
                print(result, flush=True)
                if result["state"] != "completed":
                    return
                if self.remaining:
                    await self.pause(drive.COOLDOWN)
        finally:
            drive.stop_all(self.bus)
            self.bus.write_i2c_block_data(drive.ADDRESS, 0x07, [0])

    async def run(self, mode, folder, capture):
        async with asyncio.TaskGroup() as group:
            group.create_task(self.serve())
            try:
                await self.survey(mode, folder, capture)
            finally:
                self.done.set()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("range", "scan", "survey"))
    args = parser.parse_args()
    drive.check_operator()
    from smbus2 import SMBus
    from server import capture
    with updater.exclusive(), SMBus(1) as bus:
        folder = None
        if args.mode != "range":
            folder = Path(tempfile.mkdtemp(prefix="ava-survey-", dir="/dev/shm"))
            print("Private local frames:", folder, flush=True)
        asyncio.run(Scout(bus).run(args.mode, folder, capture))


if __name__ == "__main__":
    main()
