"""STOMP 1.2 framing contracts; no fixtures represent captured Ebinex traffic."""

from pathlib import Path

import pytest

from ebinex_sdk.exceptions import TransportError
from ebinex_sdk.protocols import stomp


def test_encode_decode_utf8_and_nul_using_byte_content_length() -> None:
    frame = stomp.StompFrame("MESSAGE", {"destination": "/synthetic"}, "ação\x00end")
    encoded = stomp.encode_frame(frame)
    assert "content-length:10\n" in encoded
    (decoded,) = stomp.decode_frames(encoded)
    assert decoded.body == frame.body
    assert decoded.headers["destination"] == "/synthetic"


def test_incremental_byte_fragmentation_and_concatenation() -> None:
    payload = (
        b"\nMESSAGE\r\ncontent-length:6\r\n\r\n"
        + "ação".encode()
        + b"\x00\r\nRECEIPT\nreceipt-id:x\n\n\x00ERROR\n\nsynthetic\x00"
    )
    for split in range(len(payload) + 1):
        decoder = stomp.StompDecoder()
        events = (*decoder.feed(payload[:split]), *decoder.feed(payload[split:]))
        decoder.finalize()
        assert [type(item) for item in events] == [
            stomp.StompHeartbeat,
            stomp.StompFrame,
            stomp.StompHeartbeat,
            stomp.StompFrame,
            stomp.StompFrame,
        ]
        assert isinstance(events[1], stomp.StompFrame)
        assert events[1].body == "ação"


def test_escaping_and_first_duplicate_header_wins() -> None:
    frame = stomp.StompFrame("SEND", {"key:line\n": "slash\\colon:cr\rnl\n"})
    (decoded,) = stomp.decode_frames(stomp.encode_frame(frame))
    assert decoded.headers["key:line\n"] == "slash\\colon:cr\rnl\n"
    (decoded,) = stomp.decode_frames("MESSAGE\nx:first\nx:second\n\n\x00")
    assert decoded.headers["x"] == "first"


@pytest.mark.parametrize("command", ["CONNECT", "CONNECTED"])
def test_connect_headers_remain_unescaped(command: str) -> None:
    frame = stomp.StompFrame(command, {"host": "literal\\c:colon"})
    encoded = stomp.encode_frame(frame)
    assert "host:literal\\c:colon\n" in encoded
    assert stomp.decode_frames(encoded)[0].headers["host"] == "literal\\c:colon"


@pytest.mark.parametrize(
    "data",
    [
        "BOGUS\n\n\x00",
        "MESSAGE\nmissing-colon\n\n\x00",
        "MESSAGE\nx:bad\\t\n\n\x00",
        "MESSAGE\ncontent-length:-1\n\n\x00",
        "MESSAGE\ncontent-length:1\n\nxx\x00",
        "MESSAGE\ncontent-length:2\n\nx\x00",
        "MESSAGE\n\nx",
        "MESSAGE\rx\n\n\x00",
        "MESSAGE\n:empty\n\n\x00",
    ],
)
def test_invalid_frames_fail_explicitly(data: str) -> None:
    with pytest.raises(TransportError):
        stomp.decode_frames(data)


def test_invalid_utf8_limits_and_failed_state() -> None:
    decoder = stomp.StompDecoder()
    with pytest.raises(TransportError):
        decoder.feed(b"MESSAGE\n\n\xff\x00")
    with pytest.raises(TransportError):
        decoder.feed(b"\n")
    with pytest.raises(TransportError):
        stomp.StompDecoder(max_frame_bytes=16).feed(b"MESSAGE\ncontent-length:999\n\n")
    with pytest.raises(TransportError):
        stomp.StompDecoder(max_headers=1).feed(b"MESSAGE\na:1\nb:2\n\n\x00")
    with pytest.raises(TransportError):
        stomp.StompDecoder(max_buffer_bytes=8).feed(b"MESSAGE\n\n")


def test_encoder_rejects_invalid_lengths_and_header_injection() -> None:
    for frame in [
        stomp.StompFrame("SEND", {"content-length": "1"}, "ação"),
        stomp.StompFrame("CONNECT", {"host": "line\nnext"}),
        stomp.StompFrame("SEND", {"x": "\x00"}),
    ]:
        with pytest.raises(TransportError):
            stomp.encode_frame(frame)


def test_synthetic_fixture_and_heartbeat_filtering() -> None:
    data = (Path(__file__).parents[1] / "fixtures/parsers/synthetic_stomp.txt").read_text()
    assert [frame.command for frame in stomp.decode_frames(data)] == [
        "CONNECTED",
        "RECEIPT",
        "ERROR",
    ]


def test_bytewise_feed_with_zero_length_and_embedded_nul() -> None:
    payload = b"MESSAGE\ncontent-length:0\n\n\x00MESSAGE\ncontent-length:3\n\na\x00b\x00"
    decoder = stomp.StompDecoder()
    result: list[stomp.StompFrame | stomp.StompHeartbeat] = []
    for byte in payload:
        result.extend(decoder.feed(bytes([byte])))
    decoder.finalize()
    assert all(isinstance(event, stomp.StompFrame) for event in result)
    assert [event.body for event in result if isinstance(event, stomp.StompFrame)] == ["", "a\x00b"]


def test_first_content_length_wins_and_headers_are_copied() -> None:
    (frame,) = stomp.decode_frames("MESSAGE\ncontent-length:1\ncontent-length:99\n\nx\x00")
    assert frame.body == "x"
    headers = {"x": "initial"}
    frame = stomp.StompFrame("SEND", headers)
    headers["x"] = "changed"
    assert frame.headers["x"] == "initial"


@pytest.mark.parametrize(
    "limits", [{"max_frame_bytes": 0}, {"max_buffer_bytes": -1}, {"max_headers": 0}]
)
def test_parser_limits_must_be_positive(limits: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        stomp.StompDecoder(**limits)


def test_unescaped_colon_in_non_connect_headers_fails() -> None:
    with pytest.raises(TransportError):
        stomp.decode_frames("MESSAGE\nx:raw:colon\n\n\x00")


@pytest.mark.parametrize("command", ["CONNECT", "CONNECTED", "SUBSCRIBE", "RECEIPT"])
def test_control_frames_reject_bodies_in_both_directions(command: str) -> None:
    with pytest.raises(TransportError):
        stomp.encode_frame(stomp.StompFrame(command, {}, "invalid-body"))
    with pytest.raises(TransportError):
        stomp.decode_frames(command + "\n\ninvalid-body\x00")


def test_frame_repr_hides_headers_and_body() -> None:
    frame = stomp.StompFrame("CONNECT", {"Authorization": "synthetic-private"}, "synthetic-body")
    assert "synthetic-private" not in repr(frame)
    assert "synthetic-body" not in repr(frame)
