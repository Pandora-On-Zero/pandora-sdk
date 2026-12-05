# pandora-glove

Hands from the 01 Glove app in a few lines of Python. The app does the work
(the receiver, calibration, the hand model); this library connects to it over
its [wire protocol](../PROTOCOL.md) and hands you each glove as joint angles,
curls, a wrist orientation and, if you want it, the full skeleton. It is pure
Python: its only dependencies are `websockets` and `msgpack`.

```python
import pandora_glove

with pandora_glove.connect() as gloves:
    gloves.subscribe(hands=["right"], rate_hz=50, bones=False)
    for hand in gloves.frames():
        print(hand.angles_deg[1])    # index: MCP, PIP, DIP flexion, MCP abduction
```

## Installing

```bash
pip install pandora-glove
```

Python 3.10 or newer. In a project's dependencies, pin a range, such as
`pandora-glove>=0.1,<0.2`.

## Before you connect

The app must be running with its protocol server on: **Settings ▸ General ▸
Protocol**. For a headless run, put this in the app's `config.json` instead:

```json
"adapters": {"protocol": {"enabled": true}}
```

It listens on `127.0.0.1:21120`, this computer only. Calibrating a glove and
its sensor settings are done in the app; every program reading the glove then
gets the same hand.

## Using it

### The gloves

```python
for glove in gloves.devices():
    print(glove.id, glove.hand, glove.name, glove.connected)
```

A glove is known by its `id`, which never changes. Its hand is something about
it; two gloves can be worn on the same hand.

### Hands

`subscribe()` asks for a stream and returns what the app granted.

| Argument | Default | Meaning |
| --- | --- | --- |
| `stream` | `"frames"` | `"frames"` for finished hands, `"raw"` for what the glove sent, `"debug"` for values from inside the pipeline |
| `devices` | every glove | Glove ids to receive |
| `hands` | both | `["left"]`, `["right"]` or both |
| `rate_hz` | `0` | Messages a second per glove at most. `0` is every one |
| `bones` | `True` | Whether each frame carries the 31-bone skeleton, which is most of its size |
| `keys` | `["*"]` | Debug only: which values, as name patterns (`*` any run of characters, `?` one) |
| `cancelled` | `False` | Raw only: each reading also carries the Hall counts after earth-field cancellation |

**Every frame, in order**, for logging or anything that must not skip:

```python
for hand in gloves.frames():
    ...
```

**The hand as it is now**, for a control loop that runs at its own pace:

```python
while running:
    hand = gloves.latest("right")        # or a glove id; None before the first frame
    if hand is not None:
        robot.move(hand.angles_deg)
    time.sleep(0.01)
```

**A callback per message**, for a program that must not wait on a queue:
`gloves.on("frames", callback)` calls your function on the thread that reads
the socket, so keep it short. If it raises, the connection ends and the next
read raises `Disconnected` with your error. `gloves.on("frames", None)` goes
back to queueing.

What a frame holds, fingers always in the order thumb, index, middle, ring,
pinky:

| Field | Meaning |
| --- | --- |
| `angles_deg` | Per finger, four joint angles in degrees from the open hand: three flexions from the knuckle outward, then the sideways angle at the base. What a robot hand is driven with |
| `curl` | Per finger, 0 straight to 1 curled |
| `splay` | Per finger, −1 to +1 sideways |
| `wrist_deg` | Pitch, roll, yaw in degrees, or `None` |
| `trigger`, `grip` | Gestures the app detected |
| `bones` | 31 × (x, y, z, qw, qx, qy, qz), or `None` when you asked for `bones=False` |
| `device`, `hand`, `seq`, `time_us` | Which glove, a per-glove counter, and the app's clock in microseconds |
| `wall_time_us` | The same instant on the wall clock, microseconds since 1970 (UTC) |

Every field's exact meaning is in [PROTOCOL.md](../PROTOCOL.md).

### Raw readings and debug values

```python
gloves.subscribe("raw", devices=["NRF_GLOVE_E5D1"])
for reading in gloves.raw():
    print(reading.hall[1][0])            # index finger, proximal sensor: (x, y, z) counts
```

A raw reading also carries the glove's battery, buttons, joystick and IMU
angles. `gloves.calibration(glove_id)` gives the Hall bounds the app
normalises each finger between, for a program that maps counts itself (ask for
`cancelled=True` to get counts in the bounds' space).
`gloves.subscribe("debug", keys=["curl.*"])` and `gloves.debug()` give the
pipeline's own named values, for finding out why a hand looks the way it does.

### Why no hands arrive

```python
status = gloves.status()
print(status.link.transport, status.link.state)      # "receiver", "in_use"
for glove in status.gloves:
    print(glove.device, glove.battery_pct, glove.stalled, glove.needs_calibration)
```

Once asked, the app sends the status again whenever it changes;
`gloves.latest_status()` is the newest.

### Placing the hand on a tracker

A frame gives the hand's shape relative to its root, not where the hand is.
A tracker strapped to the glove gives that, through the offset the glove
stores:

```python
mount = gloves.tracker_offset("NRF_GLOVE_E5D1")
placer = pandora_glove.HandPlacer("right")
for frame in gloves.frames():
    placed = placer.update(time.monotonic(), my_tracker_pose(), frame.wrist_deg, mount.pose)
    if placed.state != pandora_glove.PlacementState.NONE:
        world = pandora_glove.bones_in_world(placed.root, frame.bones)
```

Poses are `(x, y, z, qw, qx, qy, qz)` in metres, in OpenVR's axes. While the
tracker is lost, the placer turns the hand with the glove's IMU for up to a
second (`imu_hold`), then holds it still (`held`).

### Sending to a glove

```python
glove = "NRF_GLOVE_E5D1"
gloves.play_rom(glove, [0, 47, 47, 0, 0, 0])                  # a library effect on two motors
gloves.play_rtp(glove, [0, 0, 0, 0, 0, 90], [150] * 6)        # the back of the hand, 150 ms
gloves.stop_haptics(glove)                                    # every motor, at once
```

### When things go wrong

| Raised | When |
| --- | --- |
| `ConnectionFailed` | Nothing could be connected to; `.code` is in `CONNECTION_FAILED_CODES` |
| `Disconnected` | The connection ended while reading; `.code` is in `DISCONNECTED_CODES` |
| `ServerError` | The app refused a request; `.code` is the protocol's error code |
| `ProtocolError` | The app speaks another protocol version (`unsupported_protocol`) |
| `TimeoutError` | A read or a request waited longer than its timeout |

## The command line

```bash
pandora-glove devices
pandora-glove status
pandora-glove watch --hand right
pandora-glove watch --raw --rate 0
```

## Working on it

```bash
cd python
pip install -e ".[dev]"
pytest
ruff check src tests ../examples
```

The tests run against a stand-in server written from PROTOCOL.md
(`tests/standin.py`), and against `tests/fixtures/rust.json`: binary messages
the app's own encoder wrote from recorded gloves, with what it reads back, and
its placement maths on sample poses. The app's own repository writes that file.
