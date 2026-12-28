# Supervised local survey

This opt-in prototype leaves the remote controls unchanged. Stop the tunnel,
factory app and other controllers. Follow the README bench procedure first.
Use a clear, flat, enclosed test area away from stairs, pets, people, loose
objects and cables. Check clearance on all sides for the entire run. Keep
motor power within reach. Stay with the robot and supervise every movement.
Ctrl+C or KEY1 requests a stop. Cut power if motion continues.

From the Pi repository root, start with wheels securely raised and head clear.
Run each command separately and check the result before continuing.

1. Local Scout commands require no head marker. Starting scan or survey in
   the foreground authorizes its camera sweep only for that run. Use Ctrl+C
   or KEY1 to stop. Removing the remote marker does not stop a local survey.
2. `.venv/bin/python scout.py range` samples the front sensor without driving.
   Check mm readings against measured distances. The code assumes I2C 0x2B,
   switch 0x07 and low/high 0x1A/0x1B. Confirm the board matches.
3. `.venv/bin/python scout.py scan` requests pan 70, 110 and 90 degrees.
   Check direction, cable slack and images. Scan and survey store local
   JPEGs in a private /dev/shm folder printed at startup. Remove the folder
   after inspection. No images are uploaded by scout.
4. `.venv/bin/python scout.py survey` first checks a flat target at 20–40 cm
   and then 1–3 m. Follow the timed prompts. Clear the target and stand clear.
   Check direction, KEY1 stop and wheel halt with wheels raised before floor
   use. Disarm and cut power before repositioning. Repeat only in a verified
   clear space with enough room for all three pulses in any allowed direction.

A survey ends within the guard's 90-second motion window. Each cycle captures
three views and samples forward range three times before a single 180 ms
pulse. Under 500 mm ends the survey. From 500 to 899 mm it requests a right
pivot. At 900 mm or more it requests forward. Maximum three pulses. No reverse.
These thresholds are experimental. The camera records observations only.
There is no mapping, edge or lateral detection, continuous braking sensor,
or guarantee of stopping distance. A stuck reading, missed echo or hardware
failure can defeat the checks. Never leave it running unattended.

Sensor references

- https://www.yahboom.net/study/RASPBOT-V2/12110/
- https://kagami.bg/en/academy/moduli/KW_R3_Board_Sensors.html
