"""Offline SockJS WebSocket framing, independent of transport and domain."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field

from ebinex_sdk.protocols._errors import ProtocolDecodeError

DEFAULT_MAX_FRAME_BYTES = 1024 * 1024


@dataclass(frozen=True)
class SockJSPacket:
    kind: str
    messages: tuple[str, ...] = field(default=(), repr=False)
    close_code: int | None = None
    close_reason: str | None = field(default=None, repr=False)


def encode_messages(messages: Sequence[str]) -> str:
    """Encode the client-to-server JSON array, without the server ``a`` prefix."""
    if isinstance(messages, str | bytes) or any(not isinstance(item, str) for item in messages):
        raise ProtocolDecodeError("Invalid SockJS messages")
    try:
        for message in messages:
            message.encode("utf-8")
    except UnicodeError:
        raise ProtocolDecodeError("Invalid SockJS UTF-8") from None
    return json.dumps(list(messages), ensure_ascii=False, separators=(",", ":"))


def decode_packet(data: str) -> SockJSPacket:
    """Decode exactly one complete server packet."""
    decoder = SockJSDecoder()
    packets = decoder.feed(data)
    decoder.finalize()
    if len(packets) != 1:
        raise ProtocolDecodeError("Expected one SockJS packet")
    return packets[0]


class SockJSDecoder:
    """Incremental server-envelope parser; an error permanently invalidates it."""

    def __init__(
        self,
        *,
        max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
        max_buffer_bytes: int = DEFAULT_MAX_FRAME_BYTES,
    ) -> None:
        if max_frame_bytes < 1 or max_buffer_bytes < 1:
            raise ValueError("Parser limits must be positive")
        self._max_frame_bytes = max_frame_bytes
        self._max_buffer_bytes = max_buffer_bytes
        self._buffer = bytearray()
        self._failed = False

    def feed(self, data: str | bytes) -> tuple[SockJSPacket, ...]:
        if self._failed:
            raise ProtocolDecodeError("SockJS parser is invalid")
        try:
            raw = data.encode("utf-8") if isinstance(data, str) else data
            if len(self._buffer) + len(raw) > self._max_buffer_bytes:
                raise ProtocolDecodeError("SockJS buffer limit exceeded")
            self._buffer.extend(raw)
            packets: list[SockJSPacket] = []
            while self._buffer:
                end = self._packet_end()
                if end is None:
                    if len(self._buffer) > self._max_frame_bytes:
                        raise ProtocolDecodeError("SockJS frame limit exceeded")
                    break
                if end > self._max_frame_bytes:
                    raise ProtocolDecodeError("SockJS frame limit exceeded")
                packets.append(self._decode(bytes(self._buffer[:end])))
                del self._buffer[:end]
            return tuple(packets)
        except (ProtocolDecodeError, UnicodeError, ValueError, RecursionError):
            self._failed = True
            self._buffer.clear()
            raise ProtocolDecodeError("Invalid or oversized SockJS packet") from None

    def finalize(self) -> None:
        """Require a clean packet boundary at end of stream."""
        if self._failed or self._buffer:
            self._failed = True
            self._buffer.clear()
            raise ProtocolDecodeError("Incomplete or invalid SockJS stream")

    def _packet_end(self) -> int | None:
        prefix = self._buffer[0]
        if prefix in (ord("o"), ord("h")):
            return 1
        if prefix not in (ord("a"), ord("c")):
            raise ProtocolDecodeError("Unknown SockJS packet")
        if len(self._buffer) < 2:
            return None
        if self._buffer[1] != ord("["):
            raise ProtocolDecodeError("Invalid SockJS envelope")
        quoted = escaped = False
        depth = 0
        for index in range(1, len(self._buffer)):
            char = self._buffer[index]
            if quoted:
                if escaped:
                    escaped = False
                elif char == ord("\\"):
                    escaped = True
                elif char == ord('"'):
                    quoted = False
            elif char == ord('"'):
                quoted = True
            elif char == ord("["):
                depth += 1
            elif char == ord("]"):
                depth -= 1
                if depth == 0:
                    return index + 1
        return None

    @staticmethod
    def _decode(raw: bytes) -> SockJSPacket:
        if raw == b"o":
            return SockJSPacket("open")
        if raw == b"h":
            return SockJSPacket("heartbeat")
        value: object = json.loads(raw[1:].decode("utf-8"))
        if not isinstance(value, list):
            raise ProtocolDecodeError("Invalid SockJS envelope")
        if raw[:1] == b"a" and all(isinstance(item, str) for item in value):
            messages = tuple(str(item) for item in value)
            for message in messages:
                message.encode("utf-8")
            return SockJSPacket("messages", messages)
        if (
            raw[:1] == b"c"
            and len(value) == 2
            and type(value[0]) is int
            and 0 <= value[0] <= 65535
            and isinstance(value[1], str)
        ):
            value[1].encode("utf-8")
            return SockJSPacket("close", close_code=value[0], close_reason=value[1])
        raise ProtocolDecodeError("Invalid SockJS packet fields")
