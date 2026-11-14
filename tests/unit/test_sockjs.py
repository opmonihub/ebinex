"""Offline framing contracts using synthetic, non-broker data."""

import json
from pathlib import Path

import pytest

from ebinex_sdk.exceptions import TransportError
from ebinex_sdk.protocols import sockjs


def test_client_encoding_is_a_json_array() -> None:
    assert json.loads(sockjs.encode_messages(["synthetic", "ação"])) == ["synthetic", "ação"]


def test_decodes_control_message_and_close_packets() -> None:
    assert sockjs.decode_packet("o").kind == "open"
    assert sockjs.decode_packet("h").kind == "heartbeat"
    assert sockjs.decode_packet('a["first","ação"]') == sockjs.SockJSPacket(
        "messages", ("first", "ação")
    )
    closed = sockjs.decode_packet('c[3000,"synthetic close"]')
    assert (closed.kind, closed.close_code, closed.close_reason) == (
        "close",
        3000,
        "synthetic close",
    )


def test_incremental_utf8_concatenation_at_every_split() -> None:
    payload = 'oha["ação", "bracket ] and \\"quote"]c[3000,"done"]'.encode()
    expected = ["open", "heartbeat", "messages", "close"]
    for split in range(len(payload) + 1):
        decoder = sockjs.SockJSDecoder()
        packets = (*decoder.feed(payload[:split]), *decoder.feed(payload[split:]))
        decoder.finalize()
        assert [packet.kind for packet in packets] == expected
        assert packets[2].messages[0] == "ação"


@pytest.mark.parametrize(
    "data", ["", "x", "a[1]", 'c[true,"x"]', "c[1]", "a{}", 'a["x",]', "oextra", 'a["\\ud800"]']
)
def test_invalid_complete_packets_fail_without_payload_echo(data: str) -> None:
    with pytest.raises(TransportError) as caught:
        sockjs.decode_packet(data)
    assert "extra" not in str(caught.value)


def test_limits_truncation_and_failed_parser_state() -> None:
    decoder = sockjs.SockJSDecoder(max_frame_bytes=8, max_buffer_bytes=8)
    assert decoder.feed('a["') == ()
    with pytest.raises(TransportError):
        decoder.feed("x" * 8)
    with pytest.raises(TransportError):
        decoder.feed("h")
    decoder = sockjs.SockJSDecoder()
    decoder.feed('a["incomplete')
    with pytest.raises(TransportError):
        decoder.finalize()


def test_synthetic_fixture() -> None:
    data = (Path(__file__).parents[1] / "fixtures/parsers/synthetic_sockjs.txt").read_bytes()
    decoder = sockjs.SockJSDecoder()
    assert [packet.kind for packet in decoder.feed(data)] == [
        "open",
        "heartbeat",
        "messages",
        "close",
    ]
    decoder.finalize()


def test_invalid_utf8_and_frame_size_are_rejected() -> None:
    with pytest.raises(TransportError):
        sockjs.SockJSDecoder().feed(b'a["\xff"]')
    with pytest.raises(TransportError):
        sockjs.SockJSDecoder(max_frame_bytes=4).feed('a["long"]')


def test_bytewise_feed_and_packet_boundaries() -> None:
    decoder = sockjs.SockJSDecoder()
    result: list[sockjs.SockJSPacket] = []
    for byte in 'a["ação"]'.encode():
        result.extend(decoder.feed(bytes([byte])))
    decoder.finalize()
    assert result == [sockjs.SockJSPacket("messages", ("ação",))]
    with pytest.raises(TransportError):
        sockjs.decode_packet("oh")


@pytest.mark.parametrize("limits", [{"max_frame_bytes": 0}, {"max_buffer_bytes": -1}])
def test_parser_limits_must_be_positive(limits: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        sockjs.SockJSDecoder(**limits)


def test_packet_repr_hides_application_messages_and_server_close_reason() -> None:
    packet = sockjs.SockJSPacket("messages", ("synthetic-private",), 1000, "synthetic-reason")
    assert "synthetic-private" not in repr(packet)
    assert "synthetic-reason" not in repr(packet)
