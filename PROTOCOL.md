# 01 Glove wire protocol, version 2

How a program gets hands from the 01 Glove app, and sends commands to its
gloves, without importing any of it: one WebSocket on localhost. This file is
the contract between the app and every client.

**Status:** the app serves this when its Protocol adapter is switched on
(Settings ▸ General ▸ Protocol, or `adapters.protocol` in
`config.json`; off by default). The Python client in this repository
([`python/`](python/), `pandora-glove` on PyPI) speaks it; its tests check it
against a stand-in server typed out from the tables below, and against
messages the app's own code wrote. The C and C++ library, released with the
app's core on [Pandora-On-Zero/Pandora-Release](https://github.com/Pandora-On-Zero/Pandora-Release/releases),
speaks it too.

## Transport

- A WebSocket at `ws://127.0.0.1:21120` (`DEFAULT_PORT`). The app listens on
  localhost only.
- Text messages are JSON objects with a string `"type"`.
- Binary messages are msgpack maps with a string `"t"`: `"frame"`, `"raw"` or
  `"debug"`.
- **Every angle is in degrees**, and its key ends in `_deg`.
- Fingers are always in the order thumb, index, middle, ring, pinky.

## Hello

Each side sends a hello as its first message and checks the other's.

Server:

```json
{"type": "hello", "protocol": 2, "server": "01glove-app", "version": "0.4.2",
 "capabilities": ["frames", "raw", "devices", "haptics", "calibration", "debug",
                  "raw_cancelled", "tracker_offset", "status"]}
```

Client:

```json
{"type": "hello", "protocol": 2, "client": "my-robot"}
```

`protocol` is one integer. A side that receives a version it does not speak
sends an `error` with code `unsupported_protocol`, naming both versions, and
closes. `capabilities` lists what this server accepts, so a client can tell an
old server from a missing feature:

| Capability | The server accepts |
| --- | --- |
| `frames` | A `subscribe` to the `frames` stream |
| `raw` | A `subscribe` to the `raw` stream |
| `devices` | The `devices` request |
| `haptics` | The `haptics` request |
| `calibration` | The `calibration` request |
| `debug` | A `subscribe` to the `debug` stream |
| `raw_cancelled` | A `subscribe` to the `raw` stream with `cancelled` |
| `tracker_offset` | The `tracker_offset` request |
| `status` | The `status` request |

## Devices

A glove is known by its id, which is unique and stable. Its hand and its name
are things about it. Two gloves may be worn on the same hand; they are two
devices, and nothing is renumbered.

Request:

```json
{"type": "devices"}
```

`connected` is false once a glove has sent nothing for two seconds.

Reply, also sent by the server whenever the list changes:

```json
{"type": "devices", "devices": [
  {"id": "NRF_GLOVE_E5D1", "hand": "right", "name": "Lab right", "connected": true},
  {"id": "NRF_GLOVE_A48D", "hand": "left", "name": "", "connected": true}]}
```

## Subscribing

```json
{"type": "subscribe", "stream": "frames", "devices": ["NRF_GLOVE_E5D1"],
 "hands": ["left", "right"], "rate_hz": 0, "bones": true}
```

| Field | Default | Meaning |
| --- | --- | --- |
| `stream` | `"frames"` | `"frames"`: the hand the pipeline makes of a glove. `"raw"`: what the glove sent. `"debug"`: values from inside the pipeline |
| `devices` | every glove | Device ids to send |
| `hands` | both | Hands to send |
| `rate_hz` | `0` | Messages a second per glove at most, up to 1000, spaced by the glove's own clock. Each one sent is the glove's newest: a frame a newer one has already followed is skipped (over Bluetooth several arrive at once). `0` is every one the glove produces |
| `bones` | `true` | Frames only: whether each carries the 31 bones, which are most of its bytes |
| `keys` | `["*"]` | Debug only: the values to send, as glob patterns over their names (`*` any run of characters, `?` one) |
| `cancelled` | `false` | Raw only: whether each message also carries the Hall counts the pipeline normalised, after earth-field cancellation (below) |

A glove is sent when it passes both filters. Most clients leave both out, or
name the hands; a client that must tell two gloves on one hand apart names the
devices.

The server answers with the same fields and `"type": "subscribed"`, then sends
that stream. A client may hold one subscription to each stream; a later
`subscribe` to a stream replaces the earlier one.

## A frame

The small, finished hand. One binary message per glove per frame:

| Key | Type | Meaning |
| --- | --- | --- |
| `t` | `"frame"` | |
| `v` | int | Protocol version, `2` |
| `seq` | int | Counts up by one per frame the server built for this device, sent or not. A gap larger than the subscribed rate explains is loss |
| `time_us` | int | When the server built the frame, microseconds on its monotonic clock. Over Bluetooth several frames are built at once, so for the glove's own spacing use `glove_ms` |
| `wall_time_us` | int | The same instant on the server's wall clock: microseconds since the Unix epoch (UTC). For lining frames up with another recording; `time_us` is the one to measure intervals with, since the wall clock can be set back |
| `glove_ms` | int | The glove's own clock for the packet the frame came from, milliseconds. Absent from an older server, and for a glove whose packets carry no clock |
| `device` | str | The glove's id |
| `hand` | `"left"` or `"right"` | |
| `mode` | str | The skeletal mode the bones were posed in: `SIMPLE`, `FULL` or `BONE_TRANSFORMS` |
| `curl` | 5 × [proximal, metacarpal, distal] | Per finger, 0 straight to 1 curled. Distal is 0 except on the thumb |
| `splay` | 5 numbers | Per finger, −1 (pinky side) to +1 (thumb side), 0 neutral |
| `angles_deg` | 5 × 4 numbers | Per finger, how far each joint has moved from the open hand (below) |
| `wrist_deg` | [pitch, roll, yaw] or nil | nil when the glove reports no orientation |
| `trigger`, `grip` | bool | Detected from the curls with the app's thresholds |
| `bones` | 31 × [x, y, z, qw, qx, qy, qz] | The OpenVR hand skeleton, as the SteamVR driver receives it (axes, units and order: [The bones' coordinate frame](#the-bones-coordinate-frame)). Absent when the subscription said `bones: false` |

`angles_deg` is what a robot hand is driven with. Per finger: three flexions
from the knuckle outward, then the sideways angle at the base.

| Finger | 1 | 2 | 3 | 4 |
| --- | --- | --- | --- | --- |
| Index to pinky | MCP flexion | PIP flexion | DIP flexion | MCP abduction |
| Thumb | CMC flexion | MCP flexion | IP flexion | CMC abduction |

Flexion is positive as the finger curls; abduction is positive toward the thumb
side, the sign of `splay`. An open hand is all zeros. They are the skeleton's
own joints with its own ranges, computed
from the full curl and splay whatever `mode` the bones are in, so a client
carries none of the app's constants.

These are the pipeline's own values,
not a conversion of them, so a client never turns rotations back into curl.

### The bones' coordinate frame

For a client that poses its own hand model, for example in a game engine.

- **Order.** The 31 entries are OpenVR's hand skeleton, in its bone order:

  | Index | Bones |
  | --- | --- |
  | 0, 1 | Root, wrist |
  | 2 to 5 | Thumb: metacarpal, proximal, distal, tip |
  | 6 to 10 | Index: metacarpal, proximal, middle, distal, tip |
  | 11 to 15, 16 to 20, 21 to 25 | Middle, ring, pinky, as the index |
  | 26 to 30 | Aux bones, thumb to pinky: each digit's metacarpal at rest, never bending |

- **Each bone is relative to its parent.** The wrist's parent is the root, each
  metacarpal's is the wrist, each further bone's is the one before it in its
  digit, and each aux bone's is the root. To place a bone in the hand, multiply
  down that chain.
- **The root is the hand's origin, not a place in the world.** It is always at
  (0, 0, 0) with no rotation. A frame carries the hand's shape only; where the
  hand is comes from whatever tracks the glove (a VR tracker or controller),
  through the glove's [tracker offset](#tracker-offset).
  The wrist sits about 16.5 cm behind the root on an open hand.
- **Axes:** OpenVR's. Right-handed, **+X right, +Y up, -Z forward**.
- **Units:** position in **metres**. Orientation is a unit quaternion in
  **w, x, y, z** order; Unity and Unreal both write quaternions x, y, z, w.
- **Which way a finger points.** Each finger bone lies along its parent's local
  **-X on the right hand and +X on the left**. The left hand is the right hand
  mirrored across X: positions have x negated, quaternions have y and z negated.
- **A known quirk of the right hand.** Below the wrist, the right hand is not an
  exact mirror of the left: every bone carries an extra 180 degree roll about its
  own X axis. Fingers bend the right way, so a posed hand looks right; a client
  that draws bone axes or attaches objects to bones sees them flipped.

Converting one bone's values, here `x y z` and `qw qx qy qz`, into an engine:

| Engine | Its axes | Position | Rotation |
| --- | --- | --- | --- |
| Unity | Left-handed, +Y up, +Z forward, metres | `new Vector3(x, y, -z)` | `new Quaternion(-qx, -qy, qz, qw)` |
| Unreal | Left-handed, +X forward, +Y right, +Z up, centimetres | `FVector(-z, x, y) * 100` | `FQuat(-qz, qx, qy, -qw)` |

These are the conversions SteamVR's own Unity and Unreal plugins apply to
OpenVR's poses. They have not yet been tried with these frames in either engine.

`wrist_deg` is the glove's own orientation estimate, not part of the skeleton, and
is not described by this section.

## A raw message

For a client that derives its own signal and wants nobody's calibration. One
binary message per glove per tracking packet:

| Key | Type | Meaning |
| --- | --- | --- |
| `t` | `"raw"` | |
| `v`, `seq`, `time_us`, `wall_time_us`, `device`, `hand` | | As in a frame |
| `glove_ms` | int | The glove's own clock for this packet, milliseconds |
| `hall` | 5 × [[x, y, z] proximal, [x, y, z] metacarpal] | Hall field per finger, in sensor counts, as the glove sent them: before earth-field cancellation. One exception: with the app's gap-fill option on, a dead sensor carries its neighbour's reading |
| `thumb_distal`, `reference` | [x, y, z] or nil | The thumb's third sensor; the back-of-hand reference sensor |
| `hall_range` | int or nil | The range the counts are in: 0 is ±5 mT, 1 is ±50 mT. nil when the server does not know |
| `sensor_ranges` | map | Sensors on a range of their own, by `"Finger/Slot"` or `"Reference"` |
| `wrist_deg` | [pitch, roll, yaw] | The glove's own wrist orientation estimate, uncorrected |
| `finger_imu_deg` | 5 × ([pitch, roll, yaw] or nil) | Each finger IMU's estimate; nil for a finger with none |
| `buttons` | map of bool | `trigger`, `a`, `b`, `system`, `power`, `stick` |
| `joystick` | [x, y] or nil | nil when no stick answered this packet |
| `battery_pct`, `charging` | int, bool | |
| `battery_mv` | int | The battery's terminal voltage, millivolts. 0 when the glove could not read it |
| `usb_power` | bool | The glove sees USB power (VBUS), whether or not it is charging |
| `gatt_commands` | bool | The glove takes commands on its GATT command characteristic; false from glove firmware older than that characteristic. The app compares it with the receiver's own report to spot a glove and receiver on mismatched firmware |

A reader of a server that does not send `battery_mv`, `usb_power` or
`gatt_commands` gets none of them (`None` in pandora-glove's `Raw`).

With `cancelled` in the subscription, each raw message also carries the Hall
counts the pipeline normalised the hand from. They are in the counts of the
`calibration` message's bounds, so a client that maps them between those bounds
with the curve the app uses for that sensor gets the frame's `curl`, where the glove's own `hall` does
not when cancellation is on:

| Key | Type | Meaning |
| --- | --- | --- |
| `hall_cancelled` | as `hall` | Per finger, the proximal and metacarpal counts after gap fill and earth-field cancellation, as the pipeline normalised them. Cancellation's own output smoothing is in them when that is set |
| `thumb_distal_cancelled` | [x, y, z] or nil | The same for the thumb's third sensor |
| `earth_cancelled` | bool | Whether the earth estimate was subtracted from any sensor of this packet |

`earth_cancelled` is false when cancellation is off for the glove, when it is on
but the glove has no hard/soft-iron fit, or when the reference read nothing
usable; the cancelled counts are then the same as `hall` and `thumb_distal`. A
sensor that read all zeros, and a finger sensor serving as the reference, are
never cancelled and keep their own counts. The reference sensor has no cancelled
counts: it is what cancellation subtracts, so `reference` is the same in both
spaces. With gap fill on, a dead sensor's cancelled counts are its neighbour's
reading with the earth cancelled in the dead sensor's own orientation, not the
neighbour's cancelled counts.

## A debug message

Named values from inside the pipeline, for finding out why a hand looks the
way it does. One binary message per glove per frame:

| Key | Type | Meaning |
| --- | --- | --- |
| `t` | `"debug"` | |
| `v`, `seq`, `time_us`, `wall_time_us`, `device`, `hand` | | As in a frame |
| `values` | map | The values whose names match the subscription's `keys`: name to a number, string, bool, nil, or list of them |

A name is `<stage>.<name>`, for example `mag.yaw`, `curl.Index.prox` or
`raw.link.rssi_dbm`; which names there are depends on the app's version. Each value is the
latest the pipeline published for that glove when the message was sent, so it
can come from a packet after the frame with the same `seq`. The names, their
units and their meaning are the pipeline's: they change when the pipeline
does, they are not held to this protocol's naming rules, and they are not part
of its version. A client that needs a value to stay asks for it to become a key
of a frame or raw message.

## Calibration

The Hall bounds each glove's curl is normalised between, as the app uses them
now, for a client that maps raw counts itself.

Request, for one glove or, with `device` left out, for every glove in the
device list:

```json
{"type": "calibration", "device": "NRF_GLOVE_E5D1"}
```

Reply, one message per glove (none when the device list is empty), also sent
by the server whenever a glove's bounds change: after a calibration, a
profile loaded, or a change of Hall range.

```json
{"type": "calibration", "device": "NRF_GLOVE_E5D1", "hall_range": 0, "extrapolated": false,
 "calibrations": {"Index": {
   "prox_min": {"x": -812, "y": 140, "z": 2210}, "prox_max": {"x": 35, "y": -12, "z": 4020},
   "meta_min": {"x": 410, "y": -96, "z": 1388}, "meta_max": {"x": 12, "y": 8, "z": 2950}}}}
```

| Key | Type | Meaning |
| --- | --- | --- |
| `device` | str | The glove's id |
| `hall_range` | int or nil | The range the bounds' counts are in, as a raw message's `hall_range`. A sensor on a range of its own (a raw message's `sensor_ranges`) has its bounds in its own range. nil when the app does not know |
| `extrapolated` | bool | The bounds were captured at another range and rescaled to this one, so they are less exact than a capture at this range |
| `calibrations` | map | Per finger that has bounds, by name (`Thumb` … `Pinky`); `{}` for a glove with no calibration |

Each finger's map has `prox_min`, `prox_max`, `meta_min` and `meta_max`, and
the thumb also `distal_min` and `distal_max`: the proximal, metacarpal and
thumb-distal sensor of a raw message's `hall` and `thumb_distal`. Each is
`{"x", "y", "z"}`, numbers in sensor counts. `_min` is the field read with the
fist closed, `_max` with the hand open. The bounds are in the counts the
pipeline normalises: after earth-field cancellation when that is on for the
glove, where a raw message's `hall` is before it; a raw message's
`hall_cancelled` is in the bounds' counts.

## Tracker offset

Where a tracker fixed to the glove (a VR tracker, a controller) sits relative
to the hand root, as the glove stores it (its profile's TRACKER section, set in
the app's tracker tab), for a client that places the hand on a tracker itself.

Request, for one glove or, with `device` left out, for every glove in the
device list:

```json
{"type": "tracker_offset", "device": "NRF_GLOVE_E5D1"}
```

Reply, one message per glove (none when the device list is empty):

```json
{"type": "tracker_offset", "device": "NRF_GLOVE_E5D1", "stored": true,
 "offset": {"pos_x": -2.0, "pos_y": -3.5, "pos_z": 5.0, "yaw": 0.0, "pitch": -15.0, "roll": 0.0},
 "pose": [-0.02, -0.035, 0.05, 0.99144, -0.13053, 0.0, 0.0]}
```

| Key | Type | Meaning |
| --- | --- | --- |
| `device` | str | The glove's id |
| `stored` | bool | false when the glove keeps no offset (all zero then) |
| `offset` | map | As stored: `pos_x`, `pos_y`, `pos_z` in centimetres and `yaw`, `pitch`, `roll` in degrees, in the tracker's own frame |
| `pose` | 7 numbers | The same offset as the hand root's pose in the tracker's frame: `[x, y, z, qw, qx, qy, qz]`, metres, [the bones' axes](#the-bones-coordinate-frame) |

The hand root's pose in the world is `pose` composed onto the tracker's world
pose: position `tracker.p + rotate(tracker.q, pose.p)`, rotation
`tracker.q * pose.q`. That is how the SteamVR driver places the hand; the
rotation is its `HmdQuaternion_FromEulerAngles(roll, pitch, yaw)`. pandora-glove
does it as `place_on_tracker`, and `HandPlacer`,
which also holds the hand at its last position, turned by the wrist IMU, while
the tracker is lost.

## Status

How the app reaches its gloves and how each listed glove is, so a client can
tell why it has no frames: no receiver, a firmware update holding the link, a
glove that stopped sending or still needs calibrating.

Request:

```json
{"type": "status"}
```

Reply, also sent to that client again whenever it changes (checked once a
second):

```json
{"type": "status",
 "link": {"transport": "receiver", "state": "in_use", "updating": false},
 "gloves": [
   {"device": "NRF_GLOVE_E5D1", "battery_pct": 82, "charging": false, "rssi_dbm": -61,
    "stalled": false, "needs_calibration": false, "firmware_mismatch": false,
    "hand_conflict": false}]}
```

| Key | Type | Meaning |
| --- | --- | --- |
| `link.transport` | str or nil | `"receiver"` or `"bluetooth"` (a glove linked directly); nil while no link is up |
| `link.state` | str | `"unavailable"` (no receiver found), `"standby"` (found, no packet yet), `"in_use"` (packets flowing), `"data_mismatch"` (packets of a layout this app does not read: glove, receiver and app versions disagree), `"parse_error"` (frames that do not decode) |
| `link.updating` | bool | A firmware update holds the link; commands are refused with `send_failed` until it ends |
| `gloves` | list | One entry per glove in the device list, in its order |
| `device` | str | The glove's id |
| `battery_pct`, `charging` | int, bool or nil | From the glove's newest packet; nil before its first |
| `rssi_dbm` | int or nil | The receiver's last signal report on the glove; nil when it has none lately |
| `stalled` | bool | No packet from the glove for a second (the device list marks it not `connected` after two) |
| `needs_calibration` | bool | The glove loaded with no curl calibration: its curl is not to be trusted until it is calibrated in the app |
| `firmware_mismatch` | bool | The glove's firmware and the receiver's are out of step: one is older, and commands may not reach the glove |
| `hand_conflict` | bool | Another paired glove claims the same hand |

## Commands for a glove

A command names one glove by its device id. The server passes it on only to a
glove that is connected (as in the device list) and answers each one: with its
reply when the app passed it on, else with an `error`.

### Haptics

One command for a glove's six motors: either ROM effects or one real-time
(RTP) frame. These are the glove's own two haptic commands.

```json
{"type": "haptics", "device": "NRF_GLOVE_E5D1", "effects": [0, 0, 47, 0, 0, 0]}
{"type": "haptics", "device": "NRF_GLOVE_E5D1",
 "amplitudes": [0, 90, 90, 0, 0, 0], "durations_ms": [300, 300, 300, 300, 300, 300]}
```

| Key | Type | Meaning |
| --- | --- | --- |
| `device` | str | The glove's id |
| `effects` | 6 ints | ROM: per motor, an effect of the DRV2625's library (Immersion Library A), 1 to 123; 0 leaves that motor alone |
| `amplitudes` | 6 ints | RTP: per motor, 1 to 127 drives it, 128 to 255 brakes it, 0 stops it and lets it coast |
| `durations_ms` | 6 ints | RTP, with `amplitudes`: per motor, how long it holds that amplitude, milliseconds, 0 to 65535; 0 is the firmware's default |

A request has `effects` or `amplitudes`, never both. Motors are in the order
thumb, index, middle, ring, pinky, back of the hand. A glove stops a motor
when its duration runs out with no newer frame, so a client that streams RTP
sends each frame with a duration longer than the gap to its next one, and an
all-zero frame to stop at once.

The app's own haptic settings still apply: which motors may be driven (all,
the back of the hand only, or none) and, for RTP, the wearer's strength, which
scales drive (1 to 127) and leaves a brake or a stop alone. At most one
command every 5 ms goes to one glove, the rate the glove takes them; a command sooner
than that is refused with `throttled`, except an RTP frame that stops every motor.

Reply:

```json
{"type": "haptics_sent", "device": "NRF_GLOVE_E5D1"}
```

## Errors

```json
{"type": "error", "code": "bad_rate", "message": "rate_hz is a number from 0 to 1000"}
```

| Code | When |
| --- | --- |
| `bad_message` | Not JSON, not an object, no `type`; or a binary message that is not one of this version's |
| `hello_expected` | The first message was not a hello |
| `unsupported_protocol` | The other side speaks another version |
| `unknown_stream`, `bad_devices`, `bad_hands`, `bad_rate`, `bad_bones`, `bad_keys`, `bad_cancelled` | A `subscribe` field that cannot be met |
| `bad_device` | A request's `device` is not a device id |
| `bad_haptics` | A command's other fields cannot be met |
| `unknown_device` | A command names a glove that is not connected, or `calibration` one not in the device list |
| `throttled` | A haptics command sooner after the last one to that glove than 5 ms |
| `send_failed` | The app could not send it: no receiver is linked, a firmware update holds the link, or the write failed |
| `unknown_type` | A request this server does not have |

After an error to a request the connection stays open, except after
`hello_expected` and `unsupported_protocol`.

## Changing the protocol

- Adding a key to a message, a new message type, a new capability or a new
  `subscribe` option does not change the version: a reader ignores keys it does
  not know.
- Changing what an existing key means, its type or its units, or removing one,
  is a new version.

## Not in the protocol

Calibrating a glove and changing how its sensors are read (its Hall range and
other settings) are done in the 01 Glove app only, so every program that reads
a glove gets the same hand. A client reads finished hands and raw readings,
drives haptics, and asks for status.
