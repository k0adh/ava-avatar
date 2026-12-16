# Ava Avatar

A Raspberry Pi 5 camera interface for a four-wheel Yahboom robot running Debian 12 ARM64. The Microdia USB webcam has produced a manual first-light photograph. A live MCP snapshot also succeeded through the dedicated tunnel.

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

`camera_snapshot()` skips ten warm-up frames and returns one
1280×720 JPEG per call. The server uses a private temporary JPEG in /dev/shm and removes it after capture. The receiving
client may store the image. Tests mock the camera and do not verify live hardware.
There is no background stream, wheel control or public HTTP listener.

## Camera head bench test

The factory driver uses I2C bus 1, address 0x2B, register 0x02 and a two-byte
payload. We provisionally map pan to servo 1 and tilt to servo 2. Verify both on
your unit. Only absolute targets 85, 90 and 95 degrees are accepted. The first
move can be large. No angle feedback or automatic centering is available.

Keep the base stationary, check cable slack and head clearance, and keep power
within reach. Stop competing controllers. Run as a user with access to
/dev/i2c-1. Use Python 3.11 or newer for the tests. With the tunnel stopped,
test one command at a time from the repository root.

```bash
touch .head-enabled
.venv/bin/python head_control.py pan 90
```

Check for binding or buzzing before trying pan 85, pan 90, then tilt 90.
Cut power if the mechanism strains. Wait for each movement to finish.
Remove the marker with `rm -f .head-enabled` before restarting the tunnel.
Refresh connector discovery to see camera_head(axis, angle). For a supervised
remote test, touch the marker again. Any authorized caller can request motion
for five minutes from its modification time. Removing the marker blocks future
commands. Expiry does not release servo torque or interrupt an existing move.
The one-second rate limit is per server process. Avoid concurrent local and
remote control. Keep client confirmation enabled. No wheels are exposed.
