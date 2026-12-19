"""On-demand Yahboom webcam adapter for MCP over stdio."""
import time
import subprocess
import updater
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from mcp.server.fastmcp import FastMCP, Image
from pydantic import StrictInt
from head_control import Axis, TARGETS, move, enabled, validate, sample_key

server = FastMCP("Ava Avatar")
camera = Lock()


@server.tool()
def camera_snapshot() -> Image:
    """Capture and share one JPEG from the robot's USB camera on request."""
    if not camera.acquire(blocking=False):
        raise RuntimeError("A snapshot is already in progress.")
    try:
        return Image(data=capture(), format="jpeg")
    finally:
        camera.release()


def capture():
    try:
        with TemporaryDirectory(dir="/dev/shm", prefix="ava-") as folder:
            output = Path(folder) / "frame.jpg"
            result = subprocess.run(
                ["/usr/bin/fswebcam", "-d", "/dev/video0", "-r", "1280x720",
                 "--no-banner", "-S", "10", str(output)],
                timeout=15, capture_output=True, env={"PATH": "/usr/bin:/bin"})
            frame = output.read_bytes() if output.is_file() else b""
            if result.returncode or not (frame.startswith(b"\xff\xd8")
                                         and frame.endswith(b"\xff\xd9")):
                log = result.stderr.decode(errors="replace").strip().splitlines()
                detail = log[-1][:200] if log else "No camera diagnostics"
                raise RuntimeError(
                    f"Capture failed (exit {result.returncode}, {len(frame)} bytes). "
                    f"{detail}. Check fuser -v /dev/video0.")
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Camera timed out after 15 seconds.") from exc
    return frame


@server.tool()
def controller_key_test() -> dict:
    """Sample KEY1 for five seconds. Press and release during the test. No motion."""
    with camera:
        return sample_key()


@server.tool(description=(
    "Capture two local images around one absolute head command. " + TARGETS +
    " Requires local enablement. Returns scene displacement only. No image upload."
))
def head_probe(axis: Axis, angle: StrictInt) -> dict:
    validate(axis, angle)
    with camera:
        if not enabled():
            raise RuntimeError("Head disabled. Enable locally for five minutes.")
        from vision import decode, offset
        before = decode(capture())
        result = {"axis": axis, "target": angle, "position_verified": False}
        try:
            move(axis, angle)
        except OSError as exc:
            return dict(result, write="uncertain", errno=exc.errno, scene="unknown")
        result["write"] = "sent"
        time.sleep(0.6)
        try:
            result.update(offset(before, decode(capture())))
        except Exception as exc:
            result.update(scene="unknown", post_error=type(exc).__name__)
        return result


@server.tool(description=(
    "Physically move one camera axis to an absolute target. " + TARGETS +
    " Requires local enablement. No photo is taken. No position feedback."
))
def camera_head(axis: Axis, angle: StrictInt) -> str:
    with camera:
        return move(axis, angle)


try:
    STARTED_AT_SHA = updater.revision("HEAD")
except RuntimeError:
    STARTED_AT_SHA = None


@server.tool()
def update_status() -> dict:
    """Report startup and checkout commits, staged update and local edits."""
    return {"startup": STARTED_AT_SHA, **updater.status()}


@server.tool()
def stage_update(commit_sha: str | None = None) -> dict:
    """Stage latest ava-avatar main, optionally requiring an exact SHA. No execution or restart."""
    return updater.stage(commit_sha)


if __name__ == "__main__":
    server.run(transport="stdio")
