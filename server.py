"""On-demand Yahboom webcam adapter for MCP over stdio."""
import subprocess
import updater
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from mcp.server.fastmcp import FastMCP, Image
from head_control import Axis, move

server = FastMCP("Ava Avatar")
camera = Lock()


@server.tool()
def camera_snapshot() -> Image:
    """Capture and share one JPEG from the robot's USB camera on request."""
    if not camera.acquire(blocking=False):
        raise RuntimeError("A snapshot is already in progress.")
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
    finally:
        camera.release()
    return Image(data=frame, format="jpeg")


@server.tool()
def camera_head(axis: Axis, angle: int) -> str:
    """Physically move one camera axis to 85, 90 or 95 absolute degrees.
    Requires local enablement. No photo is taken. No position feedback.
    """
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
def stage_update(commit_sha: str) -> dict:
    """Fetch the exact public ava-avatar main tip. No checkout, execution or restart."""
    return updater.stage(commit_sha)


if __name__ == "__main__":
    server.run(transport="stdio")
