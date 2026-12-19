"""Limited Raspbot V2 head commands. Importing this module never moves hardware."""
import argparse
import time
from pathlib import Path
from threading import Lock
from typing import Literal

Axis = Literal["pan", "tilt"]
CHANNELS = {"pan": 1, "tilt": 2}
# camservoInitFunction maps (pulse - 500) / 10 to these targets.
HOME = {"pan": 90, "tilt": 25}
# These are supervised software limits, independent of the controller's travel.
STEP = 5
ANGLES = {"pan": range(60, 121, STEP), "tilt": range(15, 61, STEP)}
TARGETS = (
    f"Pan {ANGLES['pan'][0]} to {ANGLES['pan'][-1]} degrees, "
    f"tilt {ANGLES['tilt'][0]} to {ANGLES['tilt'][-1]} degrees, "
    f"both in {STEP}-degree increments."
)
GATE = Path(__file__).resolve().with_name(".head-enabled")
lock = Lock()
last_write = float("-inf")


def write_servo(channel, angle):
    from smbus2 import SMBus
    with SMBus(1) as bus:
        bus.write_i2c_block_data(0x2B, 0x02, [channel, angle])


def validate(axis, angle):
    if axis not in CHANNELS or type(angle) is not int or angle not in ANGLES[axis]:
        raise ValueError(TARGETS)


def enabled():
    try:
        age = time.time() - GATE.stat().st_mtime
    except FileNotFoundError:
        return False
    return 0 <= age < 300


def sample_key():
    """Read only KEY1 for five seconds. Constant reads cannot diagnose a hang."""
    from smbus2 import SMBus
    samples = []
    with lock, SMBus(1) as bus:
        for _ in range(50):
            samples.append(bus.read_i2c_block_data(0x2B, 0x0D, 1)[0])
            time.sleep(0.1)
    return {"values": sorted(set(samples)), "samples": len(samples),
            "transitions": sum(a != b for a,b in zip(samples, samples[1:])),
            "head_enabled": enabled()}


def move(axis: Axis, angle: int) -> str:
    global last_write
    validate(axis, angle)
    with lock:
        if not enabled():
            raise RuntimeError("Head disabled. Enable locally for five minutes.")
        now = time.monotonic()
        if now - last_write < 1:
            raise RuntimeError("Wait one second between head commands.")
        last_write = now
        write_servo(CHANNELS[axis], angle)
    return f"Sent {axis} target {angle} degrees. Position unverified."


def home():
    """Local supervised reference pose. Recheck enablement before each write."""
    move("pan", HOME["pan"])
    time.sleep(1.1)
    move("tilt", HOME["tilt"])
    return "Sent pan 90 and tilt 25. Position unverified."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("axis", choices=["home", *CHANNELS])
    parser.add_argument("angle", type=int, nargs="?", help=TARGETS)
    args = parser.parse_args()
    if args.axis == "home":
        if args.angle is not None:
            parser.error("home takes no angle")
        print(home())
    else:
        try:
            validate(args.axis, args.angle)
        except ValueError as exc:
            parser.error(str(exc))
        print(move(args.axis, args.angle))


if __name__ == "__main__":
    main()
