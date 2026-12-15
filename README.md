# Ava Avatar

A Raspberry Pi 5 camera interface for a four-wheel Yahboom robot running Debian 12 ARM64. The Microdia USB webcam has produced a manual first-light photograph. The next milestone is a live MCP snapshot through a dedicated tunnel.

## Install on the Pi

From the repository directory as the regular user with camera access, run

```bash
sudo apt install fswebcam python3-venv
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v
```

Check the camera locally without saving a photograph.

```bash
.venv/bin/python -c 'from server import camera_snapshot; print(camera_snapshot().to_image_content().mimeType)'
```

Expect image/jpeg. If the camera is busy, identify the owner with
`sudo fuser -v /dev/video0` before changing any services.

## Connect

Configure a separate trusted MCP stdio client or tunnel profile with the absolute
path to .venv/bin/python as its command and the absolute path to server.py as its
only argument. Keep credentials outside this checkout. Only grant access to clients
you trust to request photographs. Require confirmation in the client before capture.

The only tool, `camera_snapshot()`, skips ten warm-up frames and returns one
1280×720 JPEG per call. The server uses a private temporary JPEG in /dev/shm and removes it after capture. The receiving
client may store the image. Tests mock the camera and do not verify live hardware.
There is no background stream, motor control or public HTTP listener.
