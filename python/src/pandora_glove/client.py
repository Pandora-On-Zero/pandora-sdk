"""A client of the 01 Glove app's protocol server (PROTOCOL.md).

    import pandora_glove

    with pandora_glove.connect() as gloves:
        gloves.subscribe(hands=["right"], rate_hz=50, bones=False)
        for hand in gloves.frames():
            print(hand.angles_deg)

One background thread reads the socket and sorts what arrives. Per stream the
client keeps the newest message of each glove (latest()) and a short queue of
unread ones (read(), frames(), raw(), debug()); when a queue is full its
oldest message is dropped and counted, so a slow reader gets fresh hands, not
a growing backlog. A stream given a callback (on()) skips the queue.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import (
    Any,
    overload,
)

from websockets.exceptions import ConnectionClosed, WebSocketException
from websockets.sync.client import connect as _open_socket

from pandora_glove import protocol
from pandora_glove.protocol import (
    DEFAULT_PORT,
    HAPTIC_MOTOR_COUNT,
    Calibration,
    Debug,
    Device,
    Frame,
    Haptics,
    ProtocolError,
    Raw,
    Status,
    Subscription,
    TrackerMount,
)

_log = logging.getLogger("pandora_glove")

# The text messages that answer a request. "devices", "calibration" and
# "status" are also sent unasked, when they change.
REPLIES = ("devices", "subscribed", "error", "haptics_sent", "calibration", "tracker_offset",
           "status")


class PandoraError(Exception):
    """What this package raises itself. A message the protocol does not allow
    is a ProtocolError; a wait that ran out is TimeoutError."""


class ConnectionFailed(PandoraError):
    """Nothing could be connected to. *code* says why
    (CONNECTION_FAILED_CODES); the socket's error is the __cause__."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


class Disconnected(PandoraError):
    """The connection ended. *code* says why (DISCONNECTED_CODES); the error
    that ended it, when there was one, is the __cause__."""

    def __init__(self, message: str, code: str = "") -> None:
        super().__init__(message)
        self.code = code


class ServerError(PandoraError):
    """The app refused a request. *code* is the protocol's error code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _CallbackFailed(PandoraError):
    """A callback given to on() raised, which ends the connection."""


CONNECTION_FAILED_CODES = {
    "app_not_running": "nothing answered at the app's address: it is not running, or its "
                       "Protocol adapter is off",
    "not_the_app": "something answered at the address but sent no hello",
}

DISCONNECTED_CODES = {
    "closed": "close() was called",
    "app_closed": "the app closed the connection (it quit, or turned Protocol off)",
    "connection_lost": "the connection to the app broke",
    "callback_failed": "a callback given to on() raised",
}


@dataclass(frozen=True)
class Server:
    """What the app said about itself in its hello."""
    name: str
    version: str
    protocol: int
    # The streams and requests it accepts (PROTOCOL.md § Hello).
    capabilities: tuple[str, ...]


def connect(host: str = "127.0.0.1", port: int = DEFAULT_PORT, *, name: str = "pandora-glove",
            timeout: float = 5.0, buffer: int = 256) -> Client:
    """Connect to the app and exchange hellos.

    *name* is what the app is told this program is. *timeout* is how long to
    wait for the connection, and by default for each answer after it.
    *buffer* is how many unread messages are kept per stream before the
    oldest go.
    """
    return Client(host, port, name=name, timeout=timeout, buffer=buffer)


class Client:
    """One connection to the app. Use connect(); close it or use it in a with."""

    def __init__(self, host: str, port: int, *, name: str, timeout: float, buffer: int) -> None:
        self._changed = threading.Condition()
        self._unread: dict[str, deque[Any]] = {s: deque(maxlen=buffer) for s in protocol.STREAMS}
        self._latest: dict[str, dict[str, Any]] = {s: {} for s in protocol.STREAMS}
        self._callbacks: dict[str, Callable[[Any], object]] = {}
        self._closed = False
        self._ended = False
        # Why the connection ended, when it was not close().
        self._lost = ""
        self._lost_code = ""
        self._lost_cause: BaseException | None = None
        self._dropped = 0
        # Answers to requests, oldest first (REPLIES).
        self._replies: deque[dict[str, Any]] = deque()
        self._calibrations: dict[str, Calibration] = {}
        self._status: Status | None = None
        # One request at a time: an error carries no word on what it answers.
        self._requesting = threading.Lock()
        self._timeout = timeout

        url = f"ws://{host}:{port}"
        try:
            # No proxy and no compression: this is localhost. __enter__ because
            # the library wants a `with`, and this connection outlives one
            # block; close() is what a `with` would have called.
            self._socket = _open_socket(
                url, open_timeout=timeout, compression=None, proxy=None).__enter__()
        except (OSError, TimeoutError, WebSocketException) as failed:
            raise ConnectionFailed(
                f"nothing answered at {url} ({failed}). Is the 01 Glove app running with "
                "Protocol switched on (Settings > General > Protocol)?",
                "app_not_running") from failed
        self.server = self._exchange_hellos(url, name)
        self._reader = threading.Thread(target=self._read_socket, name="pandora-glove-reader",
                                        daemon=True)
        self._reader.start()

    def _exchange_hellos(self, url: str, name: str) -> Server:
        try:
            first = self._socket.recv(timeout=self._timeout)
            if not isinstance(first, str):
                raise ProtocolError("hello_expected", "the first message must be a hello")
            hello = protocol.parse(first)
            protocol.check_hello(hello)
            self._socket.send(protocol.dumps(protocol.client_hello(name)))
        except ProtocolError as refused:
            # The spec: say why, then close.
            try:
                self._socket.send(protocol.dumps(refused.to_message()))
            except ConnectionClosed:
                pass
            self._socket.close()
            raise
        except (TimeoutError, ConnectionClosed) as failed:
            self._socket.close()
            raise ConnectionFailed(
                f"{url} answered but sent no hello ({failed or 'timed out'}); "
                "is that port the 01 Glove app's?", "not_the_app") from failed
        return Server(str(hello.get("server", "")), str(hello.get("version", "")),
                      hello["protocol"], tuple(hello.get("capabilities", ())))

    # ── requests ─────────────────────────────────────────────────────────

    def devices(self, timeout: float | None = None) -> list[Device]:
        """The gloves the app knows now, connected or not."""
        return protocol.parse_devices(self._request({"type": "devices"}, "devices", timeout))

    def subscribe(self, stream: str = "frames", *, devices: Sequence[str] | None = None,
                  hands: Sequence[str] = protocol.HANDS, rate_hz: float = 0.0,
                  bones: bool = True, keys: Sequence[str] = ("*",), cancelled: bool = False,
                  timeout: float | None = None) -> Subscription:
        """Ask for a stream: "frames" (finished hands), "raw" (what the
        glove sent) or "debug" (values from inside the pipeline). Returns
        what the app granted; nothing arrives before.

        *devices* are glove ids, None for every glove; *hands* narrows by
        hand. *rate_hz* is messages a second per glove at most, 0 for every
        one. *bones* (frames only) is whether each frame carries the 31-bone
        skeleton, most of its size. *keys* (debug only) are glob patterns
        over the value names. *cancelled* (raw only) adds the counts the
        pipeline normalised, after earth-field cancellation; an app without
        the "raw_cancelled" capability grants the subscription with it off.
        Asking again for a stream replaces the earlier subscription.
        """
        wanted = Subscription(stream, None if devices is None else tuple(devices), tuple(hands),
                              float(rate_hz), bones, tuple(keys), cancelled)
        reply = self._request(wanted.to_message(), "subscribed", timeout, stream=stream)
        return Subscription.from_message(reply)

    def status(self, timeout: float | None = None) -> Status:
        """How the app reaches its gloves and how each listed glove is: why
        no frames come, a glove that stopped sending or needs calibrating.
        Once asked, the app sends it again whenever it changes
        (latest_status())."""
        return Status.from_message(self._request({"type": "status"}, "status", timeout))

    def latest_status(self) -> Status | None:
        """The newest status the app sent, asked for or pushed; None before
        status() was first called."""
        with self._changed:
            return self._status

    # ── commands for a glove ─────────────────────────────────────────────
    #
    # Each names one glove by its id and returns once the app passed it on.
    # ServerError, with the protocol's code, when it could not:
    # "unknown_device" for a glove that is not connected, "bad_haptics" for
    # values the protocol does not allow, "throttled" sooner than 5 ms after
    # the last, "send_failed" when it could not be sent. Motors are thumb,
    # index, middle, ring, pinky, back of the hand.

    def play_rom(self, device: str, effects: Sequence[int],
                 timeout: float | None = None) -> None:
        """One effect of the motor driver's library (DRV2625, Immersion
        Library A) per motor: six ids, 1 to 123, 0 leaving that motor alone."""
        self._request(Haptics(device, effects=tuple(effects)).to_message(), "haptics_sent",
                      timeout, device=device)

    def play_rtp(self, device: str, amplitudes: Sequence[int], durations_ms: Sequence[int],
                 timeout: float | None = None) -> None:
        """Drive the motors directly: per motor an amplitude (1 to 127
        drives, 128 to 255 brakes, 0 stops) held for a duration in
        milliseconds (0 to 65535, 0 the firmware's default). To stream, send
        each frame with a duration longer than the gap to the next."""
        self._request(Haptics(device, amplitudes=tuple(amplitudes),
                              durations_ms=tuple(durations_ms)).to_message(),
                      "haptics_sent", timeout, device=device)

    def stop_haptics(self, device: str, timeout: float | None = None) -> None:
        """Stop every motor of *device* at once: an all-zero RTP frame."""
        self.play_rtp(device, [0] * HAPTIC_MOTOR_COUNT, [0] * HAPTIC_MOTOR_COUNT, timeout)

    # ── calibration bounds and tracker offset ────────────────────────────

    @overload
    def calibration(self, device: str, timeout: float | None = None) -> Calibration: ...

    @overload
    def calibration(self, device: None = None,
                    timeout: float | None = None) -> dict[str, Calibration]: ...

    def calibration(self, device: str | None = None, timeout: float | None = None
                    ) -> Calibration | dict[str, Calibration]:
        """The Hall bounds *device*'s curl is normalised between now, or with
        no device named, every glove's in devices() by id. ServerError
        "unknown_device" for a glove the app does not know."""
        if device is not None:
            return self._calibration_of(device, timeout)
        return {known.id: self._calibration_of(known.id, timeout)
                for known in self.devices(timeout)}

    def latest_calibration(self, device: str) -> Calibration | None:
        """The newest bounds the app sent for *device*, asked for or pushed
        when they changed; None before the first."""
        with self._changed:
            return self._calibrations.get(device)

    def _calibration_of(self, device: str, timeout: float | None) -> Calibration:
        reply = self._request({"type": "calibration", "device": device}, "calibration", timeout,
                              device=device)
        return protocol.parse_calibration(reply)

    @overload
    def tracker_offset(self, device: str, timeout: float | None = None) -> TrackerMount: ...

    @overload
    def tracker_offset(self, device: None = None,
                       timeout: float | None = None) -> dict[str, TrackerMount]: ...

    def tracker_offset(self, device: str | None = None, timeout: float | None = None
                       ) -> TrackerMount | dict[str, TrackerMount]:
        """Where the tracker fixed to *device* sits relative to its hand root,
        as the glove stores it: .pose is the root's pose in the tracker's
        frame, for place_on_tracker() or a HandPlacer. With no device named,
        every glove's in devices() by id."""
        if device is not None:
            return self._tracker_offset_of(device, timeout)
        return {known.id: self._tracker_offset_of(known.id, timeout)
                for known in self.devices(timeout)}

    def _tracker_offset_of(self, device: str, timeout: float | None) -> TrackerMount:
        reply = self._request({"type": "tracker_offset", "device": device}, "tracker_offset",
                              timeout, device=device)
        return protocol.parse_tracker_offset(reply)

    def _request(self, message: dict[str, Any], answer: str, timeout: float | None,
                 **match: Any) -> dict[str, Any]:
        """Send *message* and return the app's *answer* message whose keys
        hold the values in *match*; ServerError when it answers with an
        error instead."""
        timeout = self._timeout if timeout is None else timeout
        with self._requesting:
            with self._changed:
                self._replies.clear()
            try:
                self._socket.send(protocol.dumps(message))
            except ConnectionClosed as closed:
                with self._changed:
                    if self._closed or self._ended:
                        raise self._disconnected() from None
                raise Disconnected(f"the connection to the app was lost ({closed})",
                                   "connection_lost") from closed
            deadline = time.monotonic() + timeout
            with self._changed:
                while True:
                    while self._replies:
                        reply = self._replies.popleft()
                        if reply["type"] == "error":
                            raise ServerError(str(reply.get("code", "")),
                                              str(reply.get("message", "")))
                        if reply["type"] == answer and all(
                                reply.get(key) == value for key, value in match.items()):
                            return reply
                    if self._closed or self._ended:
                        raise self._disconnected()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError(
                            f"the app did not answer {message['type']!r} in {timeout:g} s")
                    self._changed.wait(remaining)

    # ── reading what arrives ─────────────────────────────────────────────

    def on(self, stream: str, callback: Callable[[Any], object] | None) -> None:
        """Call *callback* with each message of *stream* as it arrives,
        instead of queueing it; None goes back to queueing.

        It runs on the thread that reads the socket, so nothing else arrives
        until it returns: keep it short. latest() still has its messages;
        read() and the iterators get none. If it raises, the connection
        ends: reading raises Disconnected with its error."""
        self._check_stream(stream)
        with self._changed:
            if callback is None:
                self._callbacks.pop(stream, None)
            else:
                self._callbacks[stream] = callback

    def read(self, stream: str = "frames", timeout: float | None = None) -> Any:
        """The oldest unread message of *stream*, waiting for one.
        TimeoutError after *timeout* seconds; Disconnected once ended."""
        message = self._next(stream, timeout)
        if message is None:
            raise self._disconnected()
        return message

    def frames(self) -> Iterator[Frame]:
        """Each hand frame as it arrives. Ends when the client is closed;
        raises Disconnected when the app goes away."""
        return self._each("frames")

    def raw(self) -> Iterator[Raw]:
        """Each raw message as it arrives; ends as frames() does."""
        return self._each("raw")

    def debug(self) -> Iterator[Debug]:
        """Each debug message as it arrives; ends as frames() does."""
        return self._each("debug")

    def latest(self, glove: str, stream: str = "frames") -> Any:
        """The newest message of *stream* from *glove*, read or not; None
        before its first. *glove* is a device id, or "left" or "right" for
        the glove on that hand (with two on one hand, whichever sent last)."""
        self._check_stream(stream)
        with self._changed:
            newest = self._latest[stream]
            if glove in protocol.HANDS:
                on_hand = [m for m in newest.values() if m.hand == glove]
                return max(on_hand, key=lambda m: m.time_us, default=None)
            return newest.get(glove)

    @property
    def dropped(self) -> int:
        """Messages discarded unread because their stream's queue was full."""
        with self._changed:
            return self._dropped

    @property
    def ended(self) -> bool:
        """Whether the connection has ended (closed, or lost), without waiting."""
        with self._changed:
            return self._closed or self._ended

    def wait_ended(self, timeout: float | None = None) -> bool:
        """Wait up to *timeout* seconds (None: for ever) for the end; whether
        it came. end_error then says why."""
        with self._changed:
            return self._changed.wait_for(lambda: self._closed or self._ended, timeout)

    @property
    def end_error(self) -> Disconnected | None:
        """Why the connection ended, as the Disconnected a read would raise;
        None while it runs."""
        with self._changed:
            return self._disconnected() if self._closed or self._ended else None

    def _check_stream(self, stream: str) -> None:
        if stream not in self._unread:
            raise ValueError(f"no stream {stream!r}; there is {list(self._unread)}")

    def _each(self, stream: str) -> Iterator[Any]:
        while (message := self._next(stream, None)) is not None:
            yield message

    def _next(self, stream: str, timeout: float | None) -> Any:
        """The oldest unread message; None once the client is closed."""
        self._check_stream(stream)
        unread = self._unread[stream]
        with self._changed:
            if not self._changed.wait_for(
                    lambda: bool(unread) or self._closed or self._ended, timeout):
                raise TimeoutError(f"no {stream} message in {timeout:g} s")
            if unread:
                return unread.popleft()
            if self._lost:
                raise self._disconnected()
            return None

    def _disconnected(self) -> Disconnected:
        if not self._lost:
            return Disconnected("this client was closed", "closed")
        error = Disconnected(self._lost, self._lost_code)
        error.__cause__ = self._lost_cause
        return error

    # ── the socket ───────────────────────────────────────────────────────

    def _read_socket(self) -> None:
        why, code, cause = "the app closed the connection", "app_closed", None
        try:
            for message in self._socket:
                if isinstance(message, str):
                    self._on_text(message)
                else:
                    self._on_binary(bytes(message))
        except ConnectionClosed as closed:
            why, code, cause = (f"the connection to the app was lost ({closed})",
                                "connection_lost", closed)
        except _CallbackFailed as failed:
            why, code, cause = str(failed), "callback_failed", failed.__cause__
        with self._changed:
            if not self._closed:
                self._lost, self._lost_code, self._lost_cause = why, code, cause
            self._ended = True
            self._changed.notify_all()

    def _on_text(self, text: str) -> None:
        try:
            message = protocol.parse(text)
        except ProtocolError:
            return
        # Anything else is a message this version does not know: ignored.
        if message["type"] not in REPLIES:
            return
        calibration, status = None, None
        try:
            if message["type"] == "calibration":
                calibration = protocol.parse_calibration(message)
            elif message["type"] == "status":
                status = Status.from_message(message)
        except ProtocolError:
            return
        with self._changed:
            if calibration is not None:
                self._calibrations[calibration.device] = calibration
            if status is not None:
                self._status = status
            self._replies.append(message)
            self._changed.notify_all()

    def _on_binary(self, data: bytes) -> None:
        try:
            message = protocol.decode(data)
        except ProtocolError:
            return
        stream = protocol.STREAM_OF[type(message)]
        with self._changed:
            callback = self._callbacks.get(stream)
            if callback is None:
                unread = self._unread[stream]
                if len(unread) == unread.maxlen:
                    self._dropped += 1
                unread.append(message)
            self._latest[stream][message.device] = message
            self._changed.notify_all()
        if callback is not None:
            # Outside the lock, so the callback can ask this client anything.
            try:
                callback(message)
            except Exception as failed:
                _log.exception("the callback for %s raised", stream)
                raise _CallbackFailed(
                    f"the callback for {stream} raised {failed!r}") from failed

    def close(self) -> None:
        """Hang up. Iterations end; unread messages can still be read."""
        with self._changed:
            self._closed = True
            self._changed.notify_all()
        self._socket.close()
        if threading.current_thread() is not self._reader:
            self._reader.join(timeout=2.0)

    def __enter__(self) -> Client:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()
