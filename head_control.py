"""Limited Raspbot V2 head commands. Importing this module never moves hardware."""
import argparse
import time
from pathlib import Path
from threading import Lock
from typing import Literal

Axis = Literal["pan", "tilt"]
CHANNELS = {"pan": 1, "tilt": 2}
ANGLES = (85, 90, 95)
GATE = Path(__file__).resolve().with_name(".head-enabled")
lock = Lock()
last_write = float("-inf")


def write_servo(channel, angle):
    from smbus2 import SMBus
    with SMBus(1) as bus:
        bus.write_i2c_block_data(0x2B, 0x02, [channel, angle])


def move(axis: Axis, angle: int) -> str:
    global last_write
    if axis not in CHANNELS or type(angle) is not int or angle not in ANGLES:
        raise ValueError("Choose pan or tilt and 85, 90 or 95 degrees.")
    with lock:
        try:
            age = time.time() - GATE.stat().st_mtime
        except FileNotFoundError:
            age = 300
        if not 0 <= age < 300:
            raise RuntimeError("Head disabled. Enable locally for five minutes.")
        now = time.monotonic()
        if now - last_write < 1:
            raise RuntimeError("Wait one second between head commands.")
        last_write = now
        write_servo(CHANNELS[axis], angle)
    return f"Sent {axis} target {angle} degrees. Position unverified."


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("axis", choices=CHANNELS)
    parser.add_argument("angle", type=int, choices=ANGLES)
    args = parser.parse_args()
    print(move(args.axis, args.angle))
