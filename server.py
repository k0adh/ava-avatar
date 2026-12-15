"""On-demand Yahboom webcam adapter for MCP over stdio."""
import subprocess
from threading import Lock

from mcp.server.fastmcp import FastMCP, Image

server = FastMCP("Ava Avatar")
camera = Lock()


@server.tool()
def camera_snapshot() -> Image:
    """Capture and share one JPEG from the robot's USB camera on request."""
    if not camera.acquire(blocking=False):
        raise RuntimeError("A snapshot is already in progress.")
    try:
        frame = subprocess.check_output(
            ["/usr/bin/fswebcam", "-d", "/dev/video0", "-r", "1280x720",
             "--no-banner", "-S", "10", "--jpeg", "85", "-"],
            timeout=15, stderr=subprocess.PIPE, env={"PATH": "/usr/bin:/bin"})
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Camera timed out after 15 seconds.") from exc
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("Capture failed. Check permissions and fuser -v /dev/video0.") from exc
    finally:
        camera.release()
    if not frame.startswith(b"\xff\xd8") or not frame.endswith(b"\xff\xd9"):
        raise RuntimeError("Camera did not return a complete JPEG.")
    return Image(data=frame, format="jpeg")


if __name__ == "__main__":
    server.run(transport="stdio")
