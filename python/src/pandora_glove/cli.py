"""The `pandora-glove` command: look at the app's gloves without writing code.

    pandora-glove devices                    the gloves the app knows
    pandora-glove status                     the link and each glove's health
    pandora-glove watch --hand right         hands as they arrive, ten a second
    pandora-glove watch --raw --rate 0       every raw packet
    pandora-glove watch --raw --cancelled    raw counts after earth-field cancellation
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from pandora_glove.client import Client, PandoraError, connect
from pandora_glove.protocol import DEFAULT_PORT, HANDS, Frame, ProtocolError, Raw, Status


def _frame_line(hand: Frame) -> str:
    curl = " ".join(f"{finger[0]:.2f}" for finger in hand.curl)
    splay = " ".join(f"{value:+.2f}" for value in hand.splay)
    wrist = "-" if hand.wrist_deg is None else " ".join(f"{a:.0f}" for a in hand.wrist_deg)
    return (f"{hand.hand:<5}  {hand.device}  #{hand.seq}  curl {curl}  splay {splay}  "
            f"wrist {wrist}")


def _proximal(hall: Sequence[Sequence[Sequence[float]]]) -> str:
    """Each finger's proximal sensor, x,y,z."""
    return "  ".join(",".join(f"{axis:.0f}" for axis in finger[0]) for finger in hall)


def _raw_line(reading: Raw, cancelled: bool = False) -> str:
    if not cancelled:
        counts = f"hall {_proximal(reading.hall)}"
    elif reading.hall_cancelled is None:
        counts = "cancelled -"
    else:
        what = "earth cancelled" if reading.earth_cancelled else "nothing cancelled"
        counts = f"cancelled {_proximal(reading.hall_cancelled)}  {what}"
    return (f"{reading.hand:<5}  {reading.device}  #{reading.seq}  {counts}  "
            f"battery {reading.battery_pct}%")


def _status_lines(status: Status) -> list[str]:
    link = status.link
    lines = [f"link  {link.transport or '-'}  {link.state}"
             + ("  firmware update in progress" if link.updating else "")]
    for glove in status.gloves:
        notes = [name.replace("_", " ") for name in
                 ("stalled", "needs_calibration", "firmware_mismatch", "hand_conflict")
                 if getattr(glove, name)]
        battery = "-" if glove.battery_pct is None else f"{glove.battery_pct}%"
        rssi = "-" if glove.rssi_dbm is None else f"{glove.rssi_dbm} dBm"
        lines.append(f"{glove.device}  battery {battery}{' charging' if glove.charging else ''}"
                     f"  rssi {rssi}  {', '.join(notes) or 'ok'}")
    return lines


def _devices(gloves: Client) -> int:
    for device in gloves.devices():
        state = "connected" if device.connected else "silent"
        print(f"{device.id}  {device.hand:<5}  {state}  {device.name}".rstrip())
    return 0


def _status(gloves: Client) -> int:
    print("\n".join(_status_lines(gloves.status())))
    return 0


def _watch(gloves: Client, args: argparse.Namespace) -> int:
    stream = "raw" if args.raw else "frames"
    granted = gloves.subscribe(stream, devices=args.device, hands=args.hand or HANDS,
                               rate_hz=args.rate, bones=False, cancelled=args.cancelled)
    if args.cancelled and not granted.cancelled:
        print("pandora-glove: the app sends no cancelled counts (it is older than them)",
              file=sys.stderr)
    printed = 0
    while not args.count or printed < args.count:
        try:
            message = gloves.read(stream, timeout=1.0)
        except TimeoutError:
            continue
        print(_raw_line(message, args.cancelled) if args.raw else _frame_line(message),
              flush=True)
        printed += 1
    return 0


def main(argv: list[str] | None = None) -> int:
    app = argparse.ArgumentParser(add_help=False)
    app.add_argument("--host", default="127.0.0.1")
    app.add_argument("--port", type=int, default=DEFAULT_PORT)
    app.add_argument("--timeout", type=float, default=5.0, help="seconds to wait for the app")

    parser = argparse.ArgumentParser(prog="pandora-glove",
                                     description="Look at the 01 Glove app's gloves.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("devices", parents=[app], help="list the gloves the app knows")
    commands.add_parser("status", parents=[app],
                        help="how the app reaches its gloves and how each one is")
    watch = commands.add_parser("watch", parents=[app], help="print hands as they arrive")
    watch.add_argument("--raw", action="store_true",
                       help="the gloves' raw readings instead of finished hands")
    watch.add_argument("--cancelled", action="store_true",
                       help="with --raw: each finger's counts after earth-field cancellation")
    watch.add_argument("--hand", action="append", choices=HANDS, help="only this hand")
    watch.add_argument("--device", action="append", help="only this glove id (repeatable)")
    watch.add_argument("--rate", type=float, default=10.0,
                       help="lines a second per glove at most; 0 is every message (default 10)")
    watch.add_argument("--count", type=int, default=0, help="stop after this many lines")
    args = parser.parse_args(argv)
    if getattr(args, "cancelled", False) and not args.raw:
        watch.error("--cancelled goes with --raw")

    try:
        with connect(args.host, args.port, name="pandora-glove-cli",
                     timeout=args.timeout) as gloves:
            if args.command == "devices":
                return _devices(gloves)
            if args.command == "status":
                return _status(gloves)
            return _watch(gloves, args)
    except KeyboardInterrupt:
        return 0
    except (PandoraError, ProtocolError, TimeoutError) as failed:
        print(f"pandora-glove: {failed}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
