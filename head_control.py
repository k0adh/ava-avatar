"""Limited Raspbot V2 head commands. Importing this module never moves hardware."""
import argparse
import os
import stat
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Literal
from uuid import UUID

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
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
DISABLED = "Head disabled. On the Pi, use touch .head-enabled or run head_control.py stay."
lock = Lock()
last_write = float("-inf")


def write_servo(channel, angle):
    from smbus2 import SMBus
    with SMBus(1) as bus:
        bus.write_i2c_block_data(0x2B, 0x02, [channel, angle])


def validate(axis, angle):
    if axis not in CHANNELS or type(angle) is not int or angle not in ANGLES[axis]:
        raise ValueError(TARGETS)


def stay_marker():
    # An explicit local opt-in must not carry over to another boot.
    boot = UUID(BOOT_ID.read_text(encoding="ascii").strip())
    return f"stay {boot}\n".encode("ascii")


def mode():
    """An empty marker is always timed. Unknown contents fail closed."""
    try:
        fd = os.open(GATE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as marker:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                return "off"
            if info.st_size == 0:
                age = time.time() - info.st_mtime
                return "timed" if 0 <= age < 300 else "off"
            return "stay" if marker.read(64) == stay_marker() else "off"
    except (OSError, ValueError):
        return "off"


def enabled():
    return mode() != "off"


def stay():
    # Replace atomically. Never expose a half-written or empty marker.
    tag = stay_marker()
    with TemporaryDirectory(dir=GATE.parent) as folder:
        marker = Path(folder) / GATE.name
        marker.write_bytes(tag)
        marker.replace(GATE)


def sample_key():
    """Read only KEY1 for five seconds. Constant reads cannot diagnose a hang."""
    from smbus2 import SMBus
    samples = []
    with lock, SMBus(1) as bus:
        for _ in range(50):
            samples.append(bus.read_i2c_block_data(0x2B, 0x0D, 1)[0])
            time.sleep(0.1)
    current = mode()
    return {"values": sorted(set(samples)), "samples": len(samples),
            "transitions": sum(a != b for a,b in zip(samples, samples[1:])),
            "head_enabled": current != "off", "head_mode": current}


def move(axis: Axis, angle: int) -> str:
    return _move(axis, angle, enabled)


def _move(axis: Axis, angle: int, permitted) -> str:
    """Share servo limits across remote commands and foreground Scout runs."""
    global last_write
    validate(axis, angle)
    with lock:
        if not permitted():
            raise RuntimeError(DISABLED)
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["home", *CHANNELS, "stay", "off", "status"],
                        help="stay enables until off, launcher restart or reboot. "
                             "off and status do not move the head.")
    parser.add_argument("angle", type=int, nargs="?", help=TARGETS)
    args = parser.parse_args(argv)
    if args.action not in CHANNELS and args.angle is not None:
        parser.error(f"{args.action} takes no angle")
    if args.action == "home":
        print(home())
    elif args.action in CHANNELS:
        try:
            validate(args.action, args.angle)
        except ValueError as exc:
            parser.error(str(exc))
        print(move(args.action, args.angle))
    else:
        if args.action == "stay":
            stay()
        elif args.action == "off":
            GATE.unlink(missing_ok=True)
        print("Head mode:", mode())


if __name__ == "__main__":
    main()
