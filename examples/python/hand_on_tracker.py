"""Place the right hand in the room from a tracker's pose. my_tracker_pose()
stands in for your tracking system: (x, y, z, qw, qx, qy, qz) in metres,
OpenVR axes, or None while the tracker is lost."""
import time

import pandora_glove


def my_tracker_pose():
    return (0.0, 1.2, -0.3, 1.0, 0.0, 0.0, 0.0)


with pandora_glove.connect(name="hand-on-tracker") as gloves:
    gloves.subscribe(hands=["right"], rate_hz=60)
    first = gloves.read()
    mount = gloves.tracker_offset(first.device)
    placer = pandora_glove.HandPlacer("right")
    for frame in gloves.frames():
        placed = placer.update(time.monotonic(), my_tracker_pose(), frame.wrist_deg, mount.pose)
        if placed.state != pandora_glove.PlacementState.NONE and frame.bones is not None:
            world = pandora_glove.bones_in_world(placed.root, frame.bones)
            x, y, z = world[10][:3]                      # the index fingertip
            print(f"{placed.state:<8}  index tip at {x:+.3f} {y:+.3f} {z:+.3f} m")
