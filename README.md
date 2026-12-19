# Ava Avatar

A Raspberry Pi 5 camera and supervised motion interface for a four-wheel Yahboom Raspbot V2 running Debian 12 ARM64. The Microdia USB webcam has produced a manual first-light photograph. A live MCP snapshot also succeeded through the dedicated tunnel.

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
you trust to request photographs and motion. Keep client confirmation enabled.

`camera_snapshot()` skips ten warm-up frames and returns one
1280×720 JPEG per call. The server uses a private temporary JPEG in /dev/shm and removes it after capture. The receiving
client may store the image. Tests mock the camera and do not verify live hardware.
There is no background stream or public HTTP listener. The head and wheels
have separate local controls. Both start disabled on a fresh install.

## Keep the camera head enabled

With the tunnel running and the head and cables clear, run this once in a
second shell on the Pi.

```sh
cd ~/ava-avatar
.venv/bin/python head_control.py stay
```

Expect `Head mode: stay`. This removes the five-minute timeout for pan and
tilt. It does not move anything or change the wheel guard. Any authorized
client can request head movement in this mode, including after SSH disconnects.
The angle limits and one-second interval between commands still apply.

* Check with `.venv/bin/python head_control.py status`. The existing
  `controller_key_test()` also returns `head_mode` and `head_enabled`.
* Run `.venv/bin/python head_control.py off` before handling the robot.
  Removing `.head-enabled` has the same effect. This blocks future commands.
  It cannot interrupt a move or release servo torque.
* A Pi reboot invalidates stay mode. Starting `bash ~/ava-avatar/tunnel.sh`
  clears the marker, as does leaving `neck_test.py` after a test. Stopping
  the tunnel alone or starting `tunnel-client` directly leaves the marker
  in place on the same boot.
* For a five-minute session, run `.venv/bin/python head_control.py off`
  followed by `touch .head-enabled`. Touching an existing stay marker
  preserves its contents. Only the Pi can set the mode, never an MCP call.

## Camera head bench test

The head uses I2C bus 1, address 0x2B, register 0x02 and a two-byte payload
`[servo, angle]`. The CLI, `camera_head` and `head_probe` accept the same
absolute targets in 5° increments.

| Axis | Servo | Allowed targets | Factory home |
| --- | --- | --- | --- |
| Pan | 1 | 60° through 120° | 90° |
| Tilt | 2 | 15° through 60° | 25° |

These limits leave room for larger test movements. Verify the direction and
clearance on your own unit. The first move can be large. Repeating a target
does not add another step. There is no angle feedback or automatic centering.

Keep the base stationary, check cable slack and head clearance, and keep power
within reach. Stop competing controllers. Run as a user with access to
/dev/i2c-1. Use Python 3.11 or newer for the tests. With the tunnel stopped,
test one command at a time from the repository root.

```bash
touch .head-enabled
.venv/bin/python head_control.py pan 90
```

The factory camservoInitFunction sets pan 90 then tilt 25. Physical level and
left/right depend on mounting. To check tilt alone, start with a clear view
of a fixed, textured background and adequate clearance. From the reference
pose, `head_probe("tilt", 40)` requests a 15° change without sending a pan
command. Inspect the result before requesting a return to 25°. Check upper
clearance and cable slack at 45° before trying higher targets. A request for
60° after 45° increases the target by 15°. Actual travel is unmeasured.

For a supervised test with the tunnel stopped and marker enabled, run
`.venv/bin/python neck_test.py`. This prompts before homing and before each
axis test, uses local photographs and removes the marker on exit. Each test
requests 5° above home by default. Use `--step 10` or `--step 15` if a
smaller change is hard to see. For example, `--step 15` tests pan 105° and
tilt 40°, returning each axis to its home target after a successful write
and post-capture. Keep the background fixed and well lit. An
interrupted or failed run may leave the head off centre. Check for binding or
buzzing before continuing. To request just the reference pose locally use
`.venv/bin/python head_control.py home` with the marker enabled.
Cut power if the mechanism strains. Wait for each movement to finish.
Remove the marker with `rm -f .head-enabled` before restarting the tunnel.
Refresh connector discovery to see camera_head(axis, angle). For a supervised
remote test, create the empty marker again. Any authorized caller can request
motion for five minutes from its modification time in timed mode.
The one-second rate limit is per server process. Avoid concurrent local and
remote control. Keep client confirmation enabled.

## First wheel test

Support the chassis securely with **all four wheels off the ground**. Keep
hands, hair and cables clear. Stay with the robot and keep the motor power
switch within reach. Cut power immediately if a wheel keeps turning.

Leave the tunnel running. In a second SSH terminal on the Pi, use the same
account as the tunnel. Stop other controllers first. The guard checks for
the factory `raspbot.pyc` process at startup. On the stock image, if that
app has restarted, close it with `sh ~/project_demo/raspbot/killprocess.sh`.

```sh
cd ~/ava-avatar
.venv/bin/python drive.py bench
```

This opens a 90-second window for **one forward pulse**. Starting the guard
sends zeros only. Leave it in the foreground. The head marker is independent.

1. Call `drive_status()`. A ready guard returns its mode, allowed directions,
   pulse length, power and a single-use `step_id` valid for up to 20 seconds.
2. With the operator watching, call `drive_step("forward", step_id)` once.
   Check the direction of each wheel and verify that all four stop. The
   bench guard exits after that pulse. A successful write cannot confirm
   physical movement or braking. Never replay a timed-out command.
3. To disarm early, press Ctrl+C in the guard terminal or hold KEY1 on the
   board. `drive_stop()` and `.venv/bin/python drive.py stop` request zeros
   even without a step ID or a running guard. Check the wheels in person.

The Pi controls the pulse independently of the tunnel. It uses a 180 ms
software timer and power 50 out of 255. It polls KEY1 and attempts two
rounds of zero writes on all channels when stopping. This follows the
installed Raspbot driver on I²C bus 1 at 0x2B, register 0x01, with payload
`[motor ID 0–3, direction bit, power]`. A stalled Pi, blocked bus or failed
controller can defeat software stops. Keep a physical power cutoff available.

## Supervised floor mode

After the bench test, `.venv/bin/python drive.py floor` permits up to three
pulses in 90 seconds. Use this short session to check `reverse`, `turn_left`
and `turn_right` with the wheels still raised. Disarm before moving the robot
onto a flat, clear patch away from stairs, feet, pets and cables.

For a longer session, leave the tunnel running and use a second terminal
on the Pi. Run this once and keep the terminal in the foreground.

```sh
cd ~/ava-avatar
.venv/bin/python drive.py floor --stay
```

**Stay with the robot while armed.** The terminal prints
`Ready for floor mode until stopped.` There is no session timeout or move
count limit. A ready `drive_status()` reports `persistent: true` and
`steps_left: null`. Any authorized client can request individual moves during
this session. The robot stays still between requests. Each move needs a
new single-use ID, valid for up to 20 seconds. The Pi still uses a 180 ms
timer at power 50/255, followed by zero commands and a two-second cooldown.
Inspect the path before every pulse. The camera takes snapshots and there
is no automatic obstacle detection.

Press **Ctrl+C** in the guard terminal, hold **KEY1**, or call `drive_stop()`
to end the session. Verify all wheels have stopped before leaving. The
guard also disarms on terminal hangup, loss of foreground control, a failed
controller read or an interrupted pulse. Losing the chat or tunnel alone
can leave an idle guard armed. Restarting the Pi always starts disarmed.
Keep motor power within reach in case a software stop fails.

If a pulse returns `interrupted`, check its `reason` in the guard terminal.
This can be a stop request or terminal loss (`guard_stopped`), a KEY1 stop
or invalid sample, a disconnected client, an incomplete start, or a timer
overrun of more than one polling interval. Verify that the wheels have
stopped and resolve the cause before starting a new session. Never replay
an interrupted command.

Only the local foreground program arms the wheels. MCP communicates with
it over a same-user Linux Unix socket. End the session before staging or
installing an update. Head permission is independent of the wheel guard.
Tests use simulated motors and isolated sockets.

### Detach the SSH window while supervising

The guard needs a foreground terminal. Shell backgrounding with `&` fails
the foreground check and Ctrl+Z stops the guard. To free the SSH window,
start a single session in [tmux](https://manpages.debian.org/bookworm/tmux/tmux.1.en.html)
on the Pi. Install it with `sudo apt install tmux` if needed.

```sh
tmux new-session -s ava-floor -c "$HOME/ava-avatar" .venv/bin/python drive.py floor --stay
```

Wait for the ready message. Press **Ctrl+B**, release, then press **D** to
detach. The guard stays in the foreground of its own terminal. The wheels
remain armed after SSH disconnects. Stay at the robot. Use
`tmux attach -t ava-floor` to watch it again. To stop it from any shell
under the same account, run
`~/ava-avatar/.venv/bin/python ~/ava-avatar/drive.py stop`. KEY1 also works.

The tunnel is a separate process. To keep it up across SSH disconnects,
start the launcher inside its own session with
`tmux new-session -s ava-tar bash "$HOME/ava-avatar/tunnel.sh"`. Stop the
old tunnel first. Review any pending update and check startup before detaching.

## Updating the Pi over MCP

The tunnel launches Python source. This updates ava-avatar, leaving the tunnel
client and virtual environment alone. Use a regular Git clone on main.
After installing this version and restarting the tunnel, refresh MCP discovery.

* `update_status()` reports the startup SHA, checkout SHA, staged SHA, previous
  SHA and whether Git sees local edits.
* `stage_update()` fetches the latest public https://github.com/k0adh/ava-avatar.git
  main tip. Only fast-forward updates can be staged. An up-to-date checkout
  clears stale staging. `stage_update(commit_sha)` additionally requires the
  full lowercase main SHA. Both leave active files alone.

After staging over MCP, stop the running tunnel with Ctrl-C. Run
`bash ~/ava-avatar/tunnel.sh` to disable head motion, review the exact staged
diff and start the tunnel. Type **apply** to test and install the reviewed
commit. Enter alone keeps the current version and restarts it. If nothing
is staged it just starts the tunnel. A failed install exits before restart.
The script uses your existing ava-tar profile and environment. Refresh connector
discovery for new tool schemas. The manual alternative follows.

Review the diff on the Pi before applying. Tests and imports run as your user
with hardware access, even in a temporary worktree. Check dependency changes
manually. Stop the tunnel before applying and keep the head disabled.

```sh
cd ~/ava-avatar
git diff HEAD refs/ava/staged
git rev-parse refs/ava/staged
# Substitute the full SHA you reviewed below.
rm -f .head-enabled
.venv/bin/python updater.py apply REVIEWED_SHA
```

Apply requires clean main, runs unit tests and imports the staged server before
fast-forwarding. Restart with `tunnel-client run --profile ava-tar` and check
update_status after refreshing discovery. If startup fails, stop the tunnel
and run `.venv/bin/python updater.py rollback PREVIOUS_SHA` with the previous
SHA printed by apply. Restart the tunnel. Rollback detaches HEAD and preserves
main. Use `git switch main` only when ready to return to that version.

## Diagnosing an unresponsive head

Ava uses smbus2 directly. No Yahboom Python package or factory daemon is
required by these tools. Keep the existing camera and motion precautions.
Install requirements before applying this release. Refresh MCP discovery
after restarting the tunnel.

* `controller_key_test()` samples bus 1, address 0x2B, register 0x0D for
  five seconds. Press and release KEY1 repeatedly while sampling. A constant
  result alone cannot establish a firmware fault.
* `head_probe("pan", 105)` takes a local baseline, issues one absolute target
  under the existing enable gate, waits 600 ms and takes another local image.
  Frames stay on the Pi. Raw camera_head remains available without photographs.
  Keep the base and scene still. Do not automatically retry a timeout or a
  failed post-capture. The servo may already have moved.

The probe compares 16 patches at 160 by 90 resolution. It searches up to
80 pixels horizontally or 45 vertically with some cross-axis drift. Positive
dx means scene features moved right, positive dy means down. A fixed background
moving right suggests a leftward pan. A downward scene shift suggests an
upward tilt. A shifted scene does not prove the shaft reached the target.
Low contrast, repeated patterns, lighting changes or excessive motion can
produce an inconclusive reading. No clear shift can also mean the head was
already at its target.

For a local read-only check with the tunnel stopped:

```sh
.venv/bin/python -c 'from head_control import sample_key; print(sample_key())'
```
