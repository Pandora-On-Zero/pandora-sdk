"""The client against the app's own code: fixtures/rust.json holds binary
messages the app's Rust encoder wrote from recorded gloves, with what its
decoder read back; text messages it wrote; and its placement maths on sample
poses. The app's own repository writes the file."""
import dataclasses
import json
import math
from pathlib import Path

import pytest

from pandora_glove import placement, protocol

FX = json.loads((Path(__file__).parent / "fixtures" / "rust.json").read_text(encoding="utf-8"))


def plain(value):
    """*value* as JSON gives it back: tuples as lists."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = dataclasses.asdict(value)
    return json.loads(json.dumps(value))


def close(a, b, tol=1e-12):
    """Equal lists of numbers, to within *tol*."""
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(close(x, y, tol) for x, y in zip(a, b, strict=True))
    return math.isclose(a, b, abs_tol=tol)


def test_the_fixture_is_this_protocol_version():
    assert FX["protocol_version"] == protocol.PROTOCOL_VERSION


@pytest.mark.parametrize("case", FX["frames"], ids=lambda c: c["vector"])
def test_a_frame_the_app_encoded_reads_as_the_app_reads_it(case):
    data = bytes.fromhex(case["hex"])

    assert protocol.kind_of(data) == "frame"
    assert plain(protocol.decode(data)) == case["decoded"]


@pytest.mark.parametrize("case", FX["raw"], ids=lambda c: c["vector"])
def test_a_raw_message_the_app_encoded_reads_as_the_app_reads_it(case):
    assert plain(protocol.decode(bytes.fromhex(case["hex"]))) == case["decoded"]


@pytest.mark.parametrize("case", FX["debug"])
def test_a_debug_message_the_app_encoded_reads_as_the_app_reads_it(case):
    assert plain(protocol.decode(bytes.fromhex(case["hex"]))) == case["decoded"]


@pytest.mark.parametrize("case", FX["refused"], ids=lambda c: c["why"])
def test_what_the_app_refuses_to_decode_is_refused_with_its_code(case):
    with pytest.raises(protocol.ProtocolError) as refused:
        protocol.decode_frame(bytes.fromhex(case["hex"]))

    assert refused.value.code == case["code"]


def test_the_hellos_are_the_apps():
    text = FX["text"]
    protocol.check_hello(text["hello"])
    assert protocol.client_hello("my-robot") == text["client_hello"]


def test_a_hello_of_another_version_is_refused():
    with pytest.raises(protocol.ProtocolError) as refused:
        protocol.check_hello({**FX["text"]["hello"], "protocol": 1})

    assert refused.value.code == "unsupported_protocol"


def test_the_requests_are_the_ones_the_app_writes():
    text = FX["text"]
    assert protocol.Subscription("raw", ("NRF_GLOVE_E5D1",), ("right",), 50.0, True, ("*",),
                                 True).to_message() == text["subscription"]
    assert protocol.Haptics("NRF_GLOVE_E5D1", effects=(0, 0, 47, 0, 0, 0)).to_message() == \
        text["haptics_rom"]
    assert protocol.Haptics("NRF_GLOVE_E5D1", amplitudes=(0, 90, 90, 0, 0, 0),
                            durations_ms=(300,) * 6).to_message() == text["haptics_rtp"]


def test_the_replies_the_app_writes_parse():
    text = FX["text"]
    assert protocol.parse_devices(text["devices"]) == [
        protocol.Device("NRF_GLOVE_E5D1", "right", "Lab right", True),
        protocol.Device("NRF_GLOVE_A48D", "left", "", False)]
    assert plain(protocol.Status.from_message(text["status"])) == text["status_parsed"]


def test_a_tracker_offset_is_the_apps_pose():
    for case in FX["placement"]["tracker_offset_pose"]:
        assert close(placement.tracker_offset_pose(case["offset"]), case["pose"])


def test_a_hand_placed_on_a_tracker_is_where_the_app_places_it():
    case = FX["placement"]["place_on_tracker"]
    assert close(placement.place_on_tracker(case["tracker"], case["offset"]), case["root"])


def test_bones_in_the_world_are_where_the_app_puts_them():
    case = FX["placement"]["bones_in_world"]
    assert close(placement.bones_in_world(case["root"], case["bones"]), case["world"])


@pytest.mark.parametrize("run", FX["placement"]["hand_placer"], ids=lambda r: r["hand"])
def test_a_hand_placer_follows_the_tracker_and_the_imu_as_the_apps_does(run):
    placer = placement.HandPlacer(run["hand"], run["max_imu_hold_s"])

    for step in run["steps"]:
        got = placer.update(step["t_s"], step["tracker"], step["wrist_deg"], run["offset"])
        assert got.state == step["state"]
        assert close(got.root, step["root"], 1e-9)
