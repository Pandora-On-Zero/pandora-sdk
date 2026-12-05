"""The protocol's messages (PROTOCOL.md) as Python values, in pure Python.

Text messages are JSON objects; binary ones are msgpack maps. decode() turns a
binary message into a Frame, Raw or Debug and refuses what PROTOCOL.md does
not allow, with the protocol's error codes; the parse_* functions and
from_message() read the text replies.
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import msgpack

PROTOCOL_VERSION = 2
DEFAULT_PORT = 21120
MAX_RATE_HZ = 1000.0
HANDS = ("left", "right")
STREAMS = ("frames", "raw", "debug")
FINGERS = ("Thumb", "Index", "Middle", "Ring", "Pinky")
TRANSPORTS = ("receiver", "bluetooth")
LINK_STATES = ("unavailable", "standby", "in_use", "data_mismatch", "parse_error")
# Motors per glove: thumb, index, middle, ring, pinky, back of the hand.
HAPTIC_MOTOR_COUNT = 6
BONE_COUNT = 31

Vec3 = tuple[float, float, float]
Pose = tuple[float, float, float, float, float, float, float]


class ProtocolError(ValueError):
    """A message the protocol does not allow. *code* is the protocol's error
    code (PROTOCOL.md § Errors)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code

    def to_message(self) -> dict[str, Any]:
        return {"type": "error", "code": self.code, "message": str(self)}


def _bad(message: str) -> ProtocolError:
    return ProtocolError("bad_message", message)


# ── text messages ────────────────────────────────────────────────────────────

def dumps(message: Mapping[str, Any]) -> str:
    return json.dumps(message, ensure_ascii=False)


def parse(text: str) -> dict[str, Any]:
    """One text message; ProtocolError "bad_message" when it is not a JSON
    object with a string "type"."""
    try:
        message = json.loads(text)
    except ValueError:
        raise _bad("a text message must be JSON") from None
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise _bad("a text message is a JSON object with a string \"type\"")
    return message


def client_hello(client: str, protocol: int = PROTOCOL_VERSION) -> dict[str, Any]:
    return {"type": "hello", "protocol": protocol, "client": client}


def check_hello(message: Mapping[str, Any]) -> None:
    """ProtocolError "hello_expected" for anything but a hello,
    "unsupported_protocol" for a hello of another version."""
    if message.get("type") != "hello":
        raise ProtocolError("hello_expected", "the first message must be a hello")
    theirs = message.get("protocol")
    if not _is_number(theirs) or theirs != PROTOCOL_VERSION:
        raise ProtocolError("unsupported_protocol",
                            f"this side speaks protocol {PROTOCOL_VERSION}, "
                            f"the other side {theirs!r}")


@dataclass(frozen=True)
class Device:
    """One glove the app knows. *id* is unique and stable; two gloves may be
    on the same hand."""
    id: str
    hand: str
    name: str = ""
    connected: bool = True


def parse_devices(message: Mapping[str, Any]) -> list[Device]:
    try:
        return [Device(str(d["id"]), str(d["hand"]), str(d.get("name", "")),
                       bool(d.get("connected", True)))
                for d in message["devices"]]
    except (KeyError, TypeError):
        raise _bad("a devices message lists objects with an id and a hand") from None


@dataclass(frozen=True)
class Subscription:
    """A subscribe request, or what the server granted (PROTOCOL.md §
    Subscribing). *devices* None is every glove."""
    stream: str = "frames"
    devices: tuple[str, ...] | None = None
    hands: tuple[str, ...] = HANDS
    rate_hz: float = 0.0
    bones: bool = True
    keys: tuple[str, ...] = ("*",)
    cancelled: bool = False

    def to_message(self) -> dict[str, Any]:
        message: dict[str, Any] = {"type": "subscribe", "stream": self.stream,
                                   "hands": list(self.hands), "rate_hz": float(self.rate_hz)}
        if self.devices is not None:
            message["devices"] = list(self.devices)
        if self.stream == "frames":
            message["bones"] = self.bones
        elif self.stream == "debug":
            message["keys"] = list(self.keys)
        elif self.stream == "raw":
            message["cancelled"] = self.cancelled
        return message

    @classmethod
    def from_message(cls, message: Mapping[str, Any]) -> Subscription:
        devices = message.get("devices")
        return cls(str(message.get("stream", "frames")),
                   None if devices is None else tuple(devices),
                   tuple(message.get("hands", HANDS)), float(message.get("rate_hz", 0.0)),
                   bool(message.get("bones", True)), tuple(message.get("keys", ("*",))),
                   bool(message.get("cancelled", False)))


@dataclass(frozen=True)
class Haptics:
    """One haptics command: *effects* (ROM) or *amplitudes* with
    *durations_ms* (RTP), six each, motors thumb to pinky then the back of
    the hand."""
    device: str
    effects: tuple[int, ...] | None = None
    amplitudes: tuple[int, ...] | None = None
    durations_ms: tuple[int, ...] | None = None

    def to_message(self) -> dict[str, Any]:
        message: dict[str, Any] = {"type": "haptics", "device": self.device}
        if self.effects is not None:
            message["effects"] = list(self.effects)
        if self.amplitudes is not None:
            message["amplitudes"] = list(self.amplitudes)
        if self.durations_ms is not None:
            message["durations_ms"] = list(self.durations_ms)
        return message


@dataclass(frozen=True)
class Calibration:
    """The Hall bounds a glove's curl is normalised between (PROTOCOL.md §
    Calibration): per finger name, per bound name ("prox_min" …), (x, y, z)
    in sensor counts."""
    device: str
    hall_range: int | None
    extrapolated: bool
    calibrations: dict[str, dict[str, Vec3]]


def parse_calibration(message: Mapping[str, Any]) -> Calibration:
    try:
        bounds = {finger: {name: (float(b["x"]), float(b["y"]), float(b["z"]))
                           for name, b in sensors.items()}
                  for finger, sensors in message["calibrations"].items()}
        return Calibration(str(message["device"]), message["hall_range"],
                           bool(message["extrapolated"]), bounds)
    except (KeyError, TypeError, AttributeError, ValueError):
        raise _bad("the calibration message is missing a field") from None


@dataclass(frozen=True)
class TrackerMount:
    """Where the tracker fixed to a glove sits relative to its hand root
    (PROTOCOL.md § Tracker offset): as stored (centimetres, degrees) and as
    the root's pose in the tracker's frame."""
    device: str
    stored: bool
    pos_x: float
    pos_y: float
    pos_z: float
    yaw: float
    pitch: float
    roll: float
    pose: Pose


def parse_tracker_offset(message: Mapping[str, Any]) -> TrackerMount:
    try:
        o = message["offset"]
        pose = [float(v) for v in message["pose"]]
        if len(pose) != 7:
            raise ValueError
        return TrackerMount(str(message["device"]), bool(message["stored"]),
                            float(o["pos_x"]), float(o["pos_y"]), float(o["pos_z"]),
                            float(o["yaw"]), float(o["pitch"]), float(o["roll"]),
                            (pose[0], pose[1], pose[2], pose[3], pose[4], pose[5], pose[6]))
    except (KeyError, TypeError, ValueError):
        raise _bad("the tracker_offset message is missing a field") from None


@dataclass(frozen=True)
class LinkStatus:
    """How the app reaches its gloves: *transport* "receiver", "bluetooth"
    or None; *state* one of LINK_STATES; *updating* while a firmware update
    holds the link."""
    transport: str | None
    state: str
    updating: bool = False


@dataclass(frozen=True)
class GloveStatus:
    """One listed glove's health and readiness (PROTOCOL.md § Status)."""
    device: str
    battery_pct: int | None = None
    charging: bool | None = None
    rssi_dbm: int | None = None
    stalled: bool = False
    needs_calibration: bool = False
    firmware_mismatch: bool = False
    hand_conflict: bool = False


_GLOVE_FLAGS = ("stalled", "needs_calibration", "firmware_mismatch", "hand_conflict")


@dataclass(frozen=True)
class Status:
    """The status message: the link, and each glove in the device list."""
    link: LinkStatus
    gloves: tuple[GloveStatus, ...] = ()

    @classmethod
    def from_message(cls, message: Mapping[str, Any]) -> Status:
        """ProtocolError "bad_message" for a missing field or an unknown
        transport or state; keys this version does not know are ignored."""
        try:
            link = message["link"]
            transport, state = link["transport"], link["state"]
            if transport is not None and transport not in TRANSPORTS:
                raise _bad(f"link.transport is one of {TRANSPORTS} or null")
            if state not in LINK_STATES:
                raise _bad(f"link.state is one of {LINK_STATES}")
            gloves = []
            for g in message["gloves"]:
                flags = [g[name] for name in _GLOVE_FLAGS]
                if not all(isinstance(f, bool) for f in flags):
                    raise _bad("a glove's flags are true or false")
                gloves.append(GloveStatus(str(g["device"]), g["battery_pct"], g["charging"],
                                          g["rssi_dbm"], *flags))
            if not isinstance(link["updating"], bool):
                raise _bad("link.updating is true or false")
            return cls(LinkStatus(transport, state, link["updating"]), tuple(gloves))
        except (KeyError, TypeError):
            raise _bad("the status message is missing a field") from None


# ── binary messages ──────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Frame:
    """The finished hand of one glove (PROTOCOL.md § A frame). Fingers go
    thumb, index, middle, ring, pinky; angles in degrees."""
    device: str
    hand: str
    seq: int
    time_us: int
    mode: str
    # Per finger: proximal, metacarpal, distal; 0 straight to 1 curled.
    curl: tuple[Vec3, ...]
    splay: tuple[float, ...]
    # Per finger: three flexions from the knuckle outward, then abduction.
    angles_deg: tuple[tuple[float, float, float, float], ...]
    wrist_deg: Vec3 | None
    trigger: bool
    grip: bool
    # 31 × (x, y, z, qw, qx, qy, qz), each relative to its parent; None
    # when the subscription said bones=False.
    bones: tuple[Pose, ...] | None = None
    wall_time_us: int | None = None
    glove_ms: int | None = None


Hall = tuple[tuple[Vec3, Vec3], ...]


@dataclass(frozen=True)
class Raw:
    """What one glove sent in one packet (PROTOCOL.md § A raw message).
    The three *_cancelled fields are None unless the subscription asked for
    them; battery_mv, usb_power and gatt_commands are None from an app that
    does not send them."""
    device: str
    hand: str
    seq: int
    time_us: int
    glove_ms: int
    # Per finger: (proximal (x, y, z), metacarpal (x, y, z)), sensor counts.
    hall: Hall
    thumb_distal: Vec3 | None
    reference: Vec3 | None
    hall_range: int | None
    sensor_ranges: dict[str, int]
    wrist_deg: Vec3
    finger_imu_deg: tuple[Vec3 | None, ...]
    buttons: dict[str, bool]
    joystick: tuple[int, int] | None
    battery_pct: int
    charging: bool
    wall_time_us: int | None = None
    hall_cancelled: Hall | None = None
    thumb_distal_cancelled: Vec3 | None = None
    earth_cancelled: bool | None = None
    battery_mv: int | None = None
    usb_power: bool | None = None
    gatt_commands: bool | None = None


@dataclass(frozen=True)
class Debug:
    """Named values from inside one glove's pipeline (PROTOCOL.md § A debug
    message)."""
    device: str
    hand: str
    seq: int
    time_us: int
    values: dict[str, Any]
    wall_time_us: int | None = None


Message = Frame | Raw | Debug

_KINDS = ("frame", "raw", "debug")
_MISSING = object()


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _unpack(data: bytes) -> dict[str, Any]:
    try:
        message = msgpack.unpackb(data, raw=False, strict_map_key=False)
    except (ValueError, TypeError):
        raise _bad("a binary message must be msgpack") from None
    if not isinstance(message, dict):
        raise _bad("a binary message is a msgpack map")
    return message


def kind_of(data: bytes) -> str | None:
    """"frame", "raw" or "debug"; None for anything else."""
    try:
        t = _unpack(data).get("t")
    except ProtocolError:
        return None
    return t if t in _KINDS else None


class _Reader:
    """Reads one message's keys; "bad_message" for a missing or mistyped one.
    A required key must be present; a nil-able one may hold nil; an optional
    one may be absent too."""

    def __init__(self, message: dict[str, Any], what: str) -> None:
        self.m = message
        self.missing = f"the {what} is missing a field"

    def fail(self) -> ProtocolError:
        return _bad(self.missing)

    def get(self, key: str) -> Any:
        if key not in self.m:
            raise self.fail()
        return self.m[key]

    def text(self, key: str) -> str:
        value = self.get(key)
        if not isinstance(value, str):
            raise self.fail()
        return value

    def int(self, key: str) -> int:
        value = self.get(key)
        if not _is_int(value):
            raise self.fail()
        return value

    def opt_int(self, key: str, required: bool = False) -> int | None:
        value = self.get(key) if required else self.m.get(key)
        if value is None:
            return None
        if not _is_int(value):
            raise self.fail()
        return value

    def flag(self, key: str) -> bool:
        value = self.get(key)
        if not isinstance(value, bool):
            raise self.fail()
        return value

    def opt_flag(self, key: str) -> bool | None:
        value = self.m.get(key)
        if value is not None and not isinstance(value, bool):
            raise self.fail()
        return value

    def numbers(self, value: Any, n: int | None = None) -> tuple[float, ...]:
        """The first *n* numbers of a list (all of them for None)."""
        if not isinstance(value, list):
            raise self.fail()
        head = value if n is None else value[:n]
        if len(head) < (n or 0) or not all(_is_number(v) for v in head):
            raise self.fail()
        return tuple(float(v) for v in head)

    def vec3(self, value: Any) -> Vec3:
        x, y, z = self.numbers(value, 3)
        return (x, y, z)

    def opt_vec3(self, value: Any) -> Vec3 | None:
        return None if value is None else self.vec3(value)

    def rows(self, key: str, n: int) -> list[tuple[float, ...]]:
        value = self.get(key)
        if not isinstance(value, list):
            raise self.fail()
        return [self.numbers(row, n) for row in value]

    def hall(self, value: Any) -> Hall:
        if not isinstance(value, list):
            raise self.fail()
        out = []
        for row in value:
            if not isinstance(row, list) or len(row) < 2:
                raise self.fail()
            out.append((self.vec3(row[0]), self.vec3(row[1])))
        return tuple(out)

    def table(self, key: str, check: Any) -> dict[str, Any]:
        value = self.get(key)
        if not isinstance(value, dict) or not all(
                isinstance(k, str) and check(v) for k, v in value.items()):
            raise self.fail()
        return dict(value)


def _header(data: bytes, kind: str) -> dict[str, Any]:
    message = _unpack(data)
    if message.get("t") != kind:
        raise _bad(f"not a \"{kind}\" message")
    v = message.get("v")
    if not _is_number(v) or v != PROTOCOL_VERSION:
        raise ProtocolError("unsupported_protocol",
                            f"this side reads version {PROTOCOL_VERSION}, got {v!r}")
    return message


def decode_frame(data: bytes) -> Frame:
    r = _Reader(_header(data, "frame"), "frame")
    bones = r.m.get("bones")
    return Frame(
        device=r.text("device"), hand=r.text("hand"), seq=r.int("seq"),
        time_us=r.int("time_us"), mode=r.text("mode"),
        curl=tuple(r.vec3(list(c)) for c in r.rows("curl", 3)),
        splay=r.numbers(r.get("splay")),
        angles_deg=tuple((a[0], a[1], a[2], a[3]) for a in r.rows("angles_deg", 4)),
        wrist_deg=r.opt_vec3(r.get("wrist_deg")),
        trigger=r.flag("trigger"), grip=r.flag("grip"),
        bones=None if bones is None else tuple(
            (b[0], b[1], b[2], b[3], b[4], b[5], b[6]) for b in r.rows("bones", 7)),
        wall_time_us=r.opt_int("wall_time_us"), glove_ms=r.opt_int("glove_ms"))


def decode_raw(data: bytes) -> Raw:
    r = _Reader(_header(data, "raw"), "raw message")
    imus = r.get("finger_imu_deg")
    if not isinstance(imus, list):
        raise r.fail()
    joystick = r.get("joystick")
    if joystick is not None:
        if not isinstance(joystick, list) or len(joystick) < 2 or not all(
                _is_int(v) for v in joystick[:2]):
            raise r.fail()
        joystick = (joystick[0], joystick[1])
    hall_cancelled = r.m.get("hall_cancelled")
    return Raw(
        device=r.text("device"), hand=r.text("hand"), seq=r.int("seq"),
        time_us=r.int("time_us"), glove_ms=r.int("glove_ms"),
        hall=r.hall(r.get("hall")),
        thumb_distal=r.opt_vec3(r.get("thumb_distal")),
        reference=r.opt_vec3(r.get("reference")),
        hall_range=r.opt_int("hall_range", required=True),
        sensor_ranges=r.table("sensor_ranges", _is_int),
        wrist_deg=r.vec3(r.get("wrist_deg")),
        finger_imu_deg=tuple(r.opt_vec3(v) for v in imus),
        buttons=r.table("buttons", lambda v: isinstance(v, bool)),
        joystick=joystick,
        battery_pct=r.int("battery_pct"), charging=r.flag("charging"),
        wall_time_us=r.opt_int("wall_time_us"),
        hall_cancelled=None if hall_cancelled is None else r.hall(hall_cancelled),
        thumb_distal_cancelled=r.opt_vec3(r.m.get("thumb_distal_cancelled")),
        earth_cancelled=r.opt_flag("earth_cancelled"),
        battery_mv=r.opt_int("battery_mv"), usb_power=r.opt_flag("usb_power"),
        gatt_commands=r.opt_flag("gatt_commands"))


def _json_value(value: Any) -> Any:
    """A debug value as JSON holds it: NaN and infinity read as None; bytes
    and non-string keys are refused."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, list):
        return [_json_value(v) for v in value]
    if isinstance(value, dict):
        if not all(isinstance(k, str) for k in value):
            raise _bad("the debug message is missing a field")
        return {k: _json_value(v) for k, v in value.items()}
    if isinstance(value, (bytes, bytearray)):
        raise _bad("the debug message is missing a field")
    return value


def decode_debug(data: bytes) -> Debug:
    r = _Reader(_header(data, "debug"), "debug message")
    values = r.get("values")
    if not isinstance(values, dict):
        raise r.fail()
    return Debug(device=r.text("device"), hand=r.text("hand"), seq=r.int("seq"),
                 time_us=r.int("time_us"), values=_json_value(values),
                 wall_time_us=r.opt_int("wall_time_us"))


def decode(data: bytes) -> Message:
    """A binary message as a Frame, Raw or Debug. ProtocolError
    "bad_message" for one this version does not know or that is missing a
    field, "unsupported_protocol" for one of another version."""
    kind = kind_of(data)
    if kind == "frame":
        return decode_frame(data)
    if kind == "raw":
        return decode_raw(data)
    if kind == "debug":
        return decode_debug(data)
    _unpack(data)
    raise _bad("not a binary message of this version")


STREAM_OF = {Frame: "frames", Raw: "raw", Debug: "debug"}
