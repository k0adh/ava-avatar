"""Supervised local head test using the same probes as MCP."""
import argparse
import time

from head_control import HOME, GATE, STEP, enabled, home
from server import head_probe


def check_axis(axis, step=STEP):
    results = []
    for target in (HOME[axis] + step, HOME[axis]):
        time.sleep(1.1)
        result = head_probe(axis, target)
        print(result, flush=True)
        if result["write"] != "sent" or result["scene"] == "unknown":
            raise RuntimeError("Stopped. Check head before further commands.")
        results.append(result)
    if any(r["scene"] != "shifted" for r in results):
        return "No clear round trip"
    primary, secondary = ("dx_160", "dy_90")
    if axis == "tilt":
        primary, secondary = secondary, primary
    a, b = results
    if any(abs(r[primary]) <= abs(r[secondary]) for r in results):
        return "Unexpected axis or diagonal shift"
    if a[primary]*b[primary] >= 0:
        return "No reversal detected"
    directions = ("left", "right") if axis == "pan" else ("up", "down")
    return "Opposing scene shifts. Increasing target suggests camera " + directions[a[primary]<0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", type=int, choices=(STEP, 10, 15), default=STEP,
                        help="Degrees above home for each confirmed round trip (default 5).")
    args = parser.parse_args()
    if not enabled():
        raise SystemExit("Enable locally with touch .head-enabled")
    try:
        if input("Clear head and cables. Type home for pan 90 then tilt 25: ") != "home":
            return
        print(home())
        for axis in HOME:
            target = HOME[axis] + args.step
            if input(f"Type {axis} to test {target} then {HOME[axis]}, Enter to stop: ") != axis:
                return
            print(axis, check_axis(axis, args.step))
    finally:
        GATE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
