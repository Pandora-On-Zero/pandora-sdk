"""Where the hand is. A frame gives the hand's shape relative to its root (the
bones) and the wrist IMU's orientation, never a position; a tracker fixed to
the glove (a VR tracker, a controller) gives the position. This places the
hand root on the tracker through the glove's tracker offset, as the SteamVR
driver does, and holds it through a tracking loss with the wrist IMU.

A pose is (x, y, z, qw, qx, qy, qz): metres and a unit quaternion, in
OpenVR's axes (+X right, +Y up, -Z forward; OpenXR uses the same), as the
bones are (PROTOCOL.md § The bones' coordinate frame).
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pandora_glove.protocol import BONE_COUNT, Pose

Quat = tuple[float, float, float, float]
Vec3 = tuple[float, float, float]
Mat3 = tuple[Vec3, Vec3, Vec3]

POSE_IDENTITY: Pose = (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0)

# How long a lost tracker's last position is held while the wrist IMU keeps
# turning the hand, in seconds.
DEFAULT_MAX_IMU_HOLD_S = 1.0

# Each bone's parent in OpenVR's hand skeleton; -1 for the root.
BONE_PARENT = (-1, 0, 1, 2, 3, 4, 1, 6, 7, 8, 9, 1, 11, 12, 13, 14, 1, 16, 17, 18, 19, 1, 21, 22,
               23, 24, 0, 0, 0, 0, 0)


def _quat_mul(a: Quat, b: Quat) -> Quat:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw)


def _rotate(v: Vec3, q: Quat) -> Vec3:
    r = _quat_mul(_quat_mul(q, (0.0, v[0], v[1], v[2])), (q[0], -q[1], -q[2], -q[3]))
    return (r[1], r[2], r[3])


def _quat_from_euler(roll: float, pitch: float, yaw: float) -> Quat:
    """Radians; the SteamVR driver's HmdQuaternion_FromEulerAngles."""
    cr, sr = math.cos(roll * 0.5), math.sin(roll * 0.5)
    cp, sp = math.cos(pitch * 0.5), math.sin(pitch * 0.5)
    cy, sy = math.cos(yaw * 0.5), math.sin(yaw * 0.5)
    return (cr * cp * cy + sr * sp * sy,
            cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy,
            sr * cp * cy - cr * sp * sy)


def _pose(position: Vec3, q: Quat) -> Pose:
    return (position[0], position[1], position[2], q[0], q[1], q[2], q[3])


def tracker_offset_pose(offset: Mapping[str, float]) -> Pose:
    """A tracker offset as stored (pos_x, pos_y, pos_z in centimetres; yaw,
    pitch, roll in degrees) as the pose of the hand root in the tracker's
    frame. TrackerMount.pose is this already."""
    q = _quat_from_euler(math.radians(offset["roll"]), math.radians(offset["pitch"]),
                         math.radians(offset["yaw"]))
    return _pose((offset["pos_x"] * 0.01, offset["pos_y"] * 0.01, offset["pos_z"] * 0.01), q)


def place_on_tracker(tracker: Sequence[float], offset: Sequence[float]) -> Pose:
    """The hand root's world pose from the tracker's world pose and the
    offset (the root's pose in the tracker's frame)."""
    q: Quat = (tracker[3], tracker[4], tracker[5], tracker[6])
    moved = _rotate((offset[0], offset[1], offset[2]), q)
    position = (tracker[0] + moved[0], tracker[1] + moved[1], tracker[2] + moved[2])
    return _pose(position, _quat_mul(q, (offset[3], offset[4], offset[5], offset[6])))


def bones_in_world(root: Sequence[float], bones: Sequence[Sequence[float]]) -> tuple[Pose, ...]:
    """Every bone's world pose from the hand root's world pose and a frame's
    bones (each relative to its parent)."""
    if len(bones) != BONE_COUNT:
        raise ValueError(f"bones are {len(bones)} poses, not {BONE_COUNT}")
    world = []
    # Parents come before their children in OpenVR's bone order.
    for i, bone in enumerate(bones):
        parent = root if BONE_PARENT[i] < 0 else world[BONE_PARENT[i]]
        world.append(place_on_tracker(parent, bone))
    return tuple(world)


def _unit(v: Vec3) -> Vec3:
    n = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / n, v[1] / n, v[2] / n)


def _root_to_body(is_left: bool) -> Mat3:
    """Rows are the wrist IMU's body axes in hand-root coordinates: Y along
    the fingers, Z out of the palm, X = Y x Z, from the rest skeleton."""
    if is_left:
        fingers, palm = (0.04187, -0.70679, -0.70619), (0.98156, -0.10285, 0.16113)
    else:
        fingers, palm = (-0.04187, -0.70679, -0.70619), (-0.98156, -0.10285, 0.16113)
    y = _unit(fingers)
    d = palm[0] * y[0] + palm[1] * y[1] + palm[2] * y[2]
    z = _unit((palm[0] - d * y[0], palm[1] - d * y[1], palm[2] - d * y[2]))
    x = (y[1] * z[2] - y[2] * z[1], y[2] * z[0] - y[0] * z[2], y[0] * z[1] - y[1] * z[0])
    return (x, y, z)


def _mat_mul(a: Mat3, b: Mat3) -> Mat3:
    rows = [tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3)]
    return ((rows[0][0], rows[0][1], rows[0][2]), (rows[1][0], rows[1][1], rows[1][2]),
            (rows[2][0], rows[2][1], rows[2][2]))


def _transpose(m: Mat3) -> Mat3:
    return ((m[0][0], m[1][0], m[2][0]), (m[0][1], m[1][1], m[2][1]),
            (m[0][2], m[1][2], m[2][2]))


def _euler_to_mat(pitch: float, roll: float, yaw: float) -> Mat3:
    """Degrees; Rz(yaw) * Ry(pitch) * Rx(roll)."""
    cr, sr = math.cos(math.radians(roll)), math.sin(math.radians(roll))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    rx: Mat3 = ((1.0, 0.0, 0.0), (0.0, cr, -sr), (0.0, sr, cr))
    ry: Mat3 = ((cp, 0.0, sp), (0.0, 1.0, 0.0), (-sp, 0.0, cp))
    rz: Mat3 = ((cy, -sy, 0.0), (sy, cy, 0.0), (0.0, 0.0, 1.0))
    return _mat_mul(_mat_mul(rz, ry), rx)


def _quat_from_matrix(m: Mat3) -> Quat:
    trace = m[0][0] + m[1][1] + m[2][2]
    if trace > 0.0:
        s = 2.0 * math.sqrt(trace + 1.0)
        q = (0.25 * s, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s)
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = 2.0 * math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2])
        q = ((m[2][1] - m[1][2]) / s, 0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s)
    elif m[1][1] > m[2][2]:
        s = 2.0 * math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2])
        q = ((m[0][2] - m[2][0]) / s, (m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s)
    else:
        s = 2.0 * math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1])
        q = ((m[1][0] - m[0][1]) / s, (m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s)
    n = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)


def _root_delta(is_left: bool, before: Sequence[float], after: Sequence[float]) -> Quat:
    """The hand root's rotation from one wrist reading (pitch, roll, yaw) to
    another, in the root's own frame; taken in the IMU's body frame, so the
    IMU's heading cancels."""
    b = _root_to_body(is_left)
    body = _mat_mul(_transpose(_euler_to_mat(before[0], before[1], before[2])),
                    _euler_to_mat(after[0], after[1], after[2]))
    return _quat_from_matrix(_mat_mul(_mat_mul(_transpose(b), body), b))


class PlacementState:
    """What a Placement rests on."""
    # Nothing yet: no tracker pose has come.
    NONE = "none"
    # On the tracker.
    TRACKED = "tracked"
    # Tracker lost: its last position, turned by the wrist IMU.
    IMU_HOLD = "imu_hold"
    # Tracker lost, with no IMU or past the hold time: the last pose.
    HELD = "held"


@dataclass(frozen=True)
class Placement:
    """The hand root's world pose and what it rests on (a PlacementState)."""
    root: Pose
    state: str


class HandPlacer:
    """Places one hand frame after frame: on the tracker while it is
    tracked; then at its last position, turned by the wrist IMU, for up to
    *max_imu_hold_s* after the last tracked frame; then frozen."""

    def __init__(self, hand: str, max_imu_hold_s: float = DEFAULT_MAX_IMU_HOLD_S) -> None:
        if hand not in ("left", "right"):
            raise ValueError(f"hand is 'left' or 'right', not {hand!r}")
        self._is_left = hand == "left"
        self._max_imu_hold_s = max_imu_hold_s
        self._last: Pose | None = None
        self._anchor: tuple[Pose, tuple[float, ...] | None, float] | None = None

    def update(self, t_s: float, tracker: Sequence[float] | None,
               wrist_deg: Sequence[float] | None, offset: Sequence[float]) -> Placement:
        """One frame: *t_s* the time in seconds; *tracker* the tracker's
        pose when it is tracked this frame, else None; *wrist_deg* the
        frame's wrist reading; *offset* the hand root's pose in the
        tracker's frame (TrackerMount.pose)."""
        wrist = None if wrist_deg is None else tuple(wrist_deg)
        if tracker is not None:
            root = place_on_tracker(tracker, offset)
            self._anchor = (root, wrist, t_s)
            self._last = root
            return Placement(root, PlacementState.TRACKED)
        if self._anchor is None or self._last is None:
            return Placement(POSE_IDENTITY, PlacementState.NONE)
        anchor, before, since = self._anchor
        if before is not None and wrist is not None and t_s - since <= self._max_imu_hold_s:
            q = _quat_mul((anchor[3], anchor[4], anchor[5], anchor[6]),
                          _root_delta(self._is_left, before, wrist))
            root = _pose((anchor[0], anchor[1], anchor[2]), q)
            self._last = root
            return Placement(root, PlacementState.IMU_HOLD)
        return Placement(self._last, PlacementState.HELD)

    def reset(self) -> None:
        """Forget everything: the next untracked frame is NONE."""
        self._last = None
        self._anchor = None
