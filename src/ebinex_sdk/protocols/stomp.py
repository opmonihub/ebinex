"""STOMP 1.2 text codecs with incremental, byte-counted framing."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ebinex_sdk.protocols._errors import ProtocolDecodeError

DEFAULT_MAX_FRAME_BYTES = 1024 * 1024
_COMMANDS = frozenset(
    {
        "CONNECT",
        "STOMP",
        "CONNECTED",
        "SEND",
        "SUBSCRIBE",
        "UNSUBSCRIBE",
        "ACK",
        "NACK",
        "BEGIN",
        "COMMIT",
        "ABORT",
        "DISCONNECT",
        "MESSAGE",
        "RECEIPT",
        "ERROR",
    }
)
_RAW_HEADERS = frozenset({"CONNECT", "CONNECTED"})
_BODY_COMMANDS = frozenset({"SEND", "MESSAGE", "ERROR"})
_ESCAPES = {"n": "\n", "r": "\r", "c": ":", "\\": "\\"}


@dataclass(frozen=True)
class StompFrame:
    command: str
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)
    body: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "headers", MappingProxyType(dict(self.headers)))


@dataclass(frozen=True)
class StompHeartbeat:
    """An EOL received outside an application frame."""


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\r", "\\r").replace("\n", "\\n").replace(":", "\\c")


def _unescape(value: str) -> str:
    result: list[str] = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "\\":
            index += 1
            if index == len(value) or value[index] not in _ESCAPES:
                raise ProtocolDecodeError("Invalid STOMP header escape")
            char = _ESCAPES[value[index]]
        result.append(char)
        index += 1
    return "".join(result)


def _length(headers: Mapping[str, str]) -> int | None:
    value = headers.get("content-length")
    if value is None:
        return None
    if not value or not value.isascii() or not value.isdecimal() or len(value) > 20:
        raise ProtocolDecodeError("Invalid STOMP content length")
    return int(value)


def encode_frame(frame: StompFrame) -> str:
    """Serialize a UTF-8 frame; lengths count body bytes, including embedded NUL."""
    try:
        if frame.command not in _COMMANDS:
            raise ProtocolDecodeError("Invalid STOMP command")
        body = frame.body.encode("utf-8")
        if body and frame.command not in _BODY_COMMANDS:
            raise ProtocolDecodeError("STOMP control commands cannot carry a body")
        headers = dict(frame.headers)
        size = _length(headers)
        if size is not None and size != len(body):
            raise ProtocolDecodeError("STOMP content length mismatch")
        if body or size is not None:
            headers["content-length"] = str(len(body))
        lines = [frame.command]
        for key, value in headers.items():
            if not key or "\x00" in key + value:
                raise ProtocolDecodeError("Invalid STOMP header")
            if frame.command in _RAW_HEADERS:
                if any(char in key for char in "\r\n:") or any(char in value for char in "\r\n"):
                    raise ProtocolDecodeError("Invalid STOMP connection header")
            else:
                key, value = _escape(key), _escape(value)
            lines.append(f"{key}:{value}")
        encoded = "\n".join(lines) + "\n\n" + frame.body + "\x00"
        encoded.encode("utf-8")
        return encoded
    except UnicodeError:
        raise ProtocolDecodeError("Invalid STOMP UTF-8") from None


def decode_frames(data: str) -> tuple[StompFrame, ...]:
    """Decode a complete stream, omitting heartbeat events for compatibility."""
    decoder = StompDecoder()
    events = decoder.feed(data)
    decoder.finalize()
    return tuple(event for event in events if isinstance(event, StompFrame))


class StompDecoder:
    """Bounded incremental decoder; create a new instance after any failure."""

    def __init__(
        self,
        *,
        max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
        max_buffer_bytes: int = DEFAULT_MAX_FRAME_BYTES,
        max_headers: int = 100,
    ) -> None:
        if min(max_frame_bytes, max_buffer_bytes, max_headers) < 1:
            raise ValueError("Parser limits must be positive")
        self._max_frame_bytes = max_frame_bytes
        self._max_buffer_bytes = max_buffer_bytes
        self._max_headers = max_headers
        self._buffer = bytearray()
        self._failed = False

    def feed(self, data: str | bytes) -> tuple[StompFrame | StompHeartbeat, ...]:
        if self._failed:
            raise ProtocolDecodeError("STOMP parser is invalid")
        try:
            raw = data.encode("utf-8") if isinstance(data, str) else data
            if len(self._buffer) + len(raw) > self._max_buffer_bytes:
                raise ProtocolDecodeError("STOMP buffer limit exceeded")
            self._buffer.extend(raw)
            events: list[StompFrame | StompHeartbeat] = []
            while self._buffer:
                parsed = self._parse()
                if parsed is None:
                    if len(self._buffer) > self._max_frame_bytes:
                        raise ProtocolDecodeError("STOMP frame limit exceeded")
                    break
                event, end = parsed
                if end > self._max_frame_bytes:
                    raise ProtocolDecodeError("STOMP frame limit exceeded")
                events.append(event)
                del self._buffer[:end]
            return tuple(events)
        except (ProtocolDecodeError, UnicodeError, ValueError):
            self._failed = True
            self._buffer.clear()
            raise ProtocolDecodeError("Invalid or oversized STOMP frame") from None

    def finalize(self) -> None:
        if self._failed or self._buffer:
            self._failed = True
            self._buffer.clear()
            raise ProtocolDecodeError("Incomplete or invalid STOMP stream")

    def _line(self, start: int) -> tuple[str, int] | None:
        end = self._buffer.find(b"\n", start)
        if end < 0:
            return None
        raw = self._buffer[start:end]
        if raw.endswith(b"\r"):
            raw = raw[:-1]
        if b"\r" in raw or b"\x00" in raw:
            raise ProtocolDecodeError("Invalid STOMP line")
        return raw.decode("utf-8"), end + 1

    def _parse(self) -> tuple[StompFrame | StompHeartbeat, int] | None:
        first = self._line(0)
        if first is None:
            return None
        command, position = first
        if command == "":
            return StompHeartbeat(), position
        if command not in _COMMANDS:
            raise ProtocolDecodeError("Invalid STOMP command")
        headers: dict[str, str] = {}
        count = 0
        while True:
            line = self._line(position)
            if line is None:
                return None
            value, position = line
            if not value:
                break
            count += 1
            if count > self._max_headers or ":" not in value:
                raise ProtocolDecodeError("Invalid STOMP headers")
            key, value = value.split(":", 1)
            if command not in _RAW_HEADERS:
                if ":" in value:
                    raise ProtocolDecodeError("Unescaped STOMP header delimiter")
                key, value = _unescape(key), _unescape(value)
            if not key:
                raise ProtocolDecodeError("Empty STOMP header name")
            headers.setdefault(key, value)
        size = _length(headers)
        if size is None:
            end = self._buffer.find(b"\x00", position)
            if end < 0:
                return None
        else:
            end = position + size
            if end + 1 > self._max_frame_bytes:
                raise ProtocolDecodeError("STOMP frame limit exceeded")
            if len(self._buffer) <= end:
                return None
            if self._buffer[end] != 0:
                raise ProtocolDecodeError("STOMP content length mismatch")
        body = self._buffer[position:end].decode("utf-8")
        if body and command not in _BODY_COMMANDS:
            raise ProtocolDecodeError("STOMP control commands cannot carry a body")
        return StompFrame(command, headers, body), end + 1
