"""The `pandora-glove` command against the stand-in server."""
from standin import frame, raw, raw_cancelled

from pandora_glove.cli import main

RIGHT, LEFT = "NRF_GLOVE_E5D1", "NRF_GLOVE_A48D"


def test_devices_prints_one_line_per_glove(app, capsys):
    code = main(["devices", "--port", str(app.port)])

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert lines == ["NRF_GLOVE_E5D1  right  connected  Lab right",
                     "NRF_GLOVE_A48D  left   silent"]


def test_watch_prints_each_frame_until_its_count_is_reached(app, capsys):
    app.replies["subscribe"] = [
        {"type": "subscribed", "stream": "frames", "hands": ["right"], "rate_hz": 10.0,
         "bones": False},
        frame(seq=1), frame(seq=2), frame(seq=3)]

    code = main(["watch", "--port", str(app.port), "--hand", "right", "--count", "2"])

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert app.of_type("subscribe") == [
        {"type": "subscribe", "stream": "frames", "hands": ["right"], "rate_hz": 10.0,
         "bones": False}]
    assert len(lines) == 2 and lines[0].startswith("right  NRF_GLOVE_E5D1  #1  ")
    assert "curl 0.12 0.50 0.00 1.00 0.75" in lines[0]


def test_watch_raw_cancelled_asks_for_the_cancelled_counts_and_prints_them(app, capsys):
    app.replies["subscribe"] = [
        {"type": "subscribed", "stream": "raw", "hands": ["left", "right"], "rate_hz": 10.0,
         "cancelled": True},
        raw_cancelled()]

    code = main(["watch", "--port", str(app.port), "--raw", "--cancelled", "--count", "1"])

    lines = capsys.readouterr().out.splitlines()
    assert code == 0
    assert app.of_type("subscribe")[0]["cancelled"] is True
    assert len(lines) == 1 and lines[0].startswith("right  NRF_GLOVE_E5D1  #41  ")
    # Each finger's proximal sensor after cancellation, not as the glove sent it.
    assert "cancelled -1,2,3  7,8,-9  13,14,15  19,20,21  25,26,27  earth cancelled" in lines[0]


def test_watch_raw_cancelled_says_when_the_app_grants_no_cancelled_counts(app, capsys):
    """An app from before the option grants the subscription without them."""
    app.replies["subscribe"] = [
        {"type": "subscribed", "stream": "raw", "hands": ["left", "right"], "rate_hz": 10.0},
        raw()]

    code = main(["watch", "--port", str(app.port), "--raw", "--cancelled", "--count", "1"])

    captured = capsys.readouterr()
    assert code == 0
    assert "no cancelled counts" in captured.err
    assert "  cancelled -  " in captured.out


def test_with_no_app_the_command_fails_with_the_reason(free_port, capsys):
    code = main(["devices", "--port", str(free_port), "--timeout", "1"])

    captured = capsys.readouterr()
    assert code == 1
    assert "Protocol" in captured.err and captured.out == ""


def test_status_prints_the_link_and_each_glove(app, capsys):
    code = main(["status", "--port", str(app.port)])

    assert code == 0
    assert capsys.readouterr().out.splitlines() == [
        "link  receiver  in_use", "NRF_GLOVE_E5D1  battery 82%  rssi -61 dBm  ok"]
