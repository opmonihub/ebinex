"""Pontos de implementação do protocolo SockJS."""

from collections.abc import Sequence
from dataclasses import dataclass

from ebinex_sdk.exceptions import FeatureNotImplementedError


@dataclass(frozen=True)
class SockJSPacket:
    kind: str
    messages: tuple[str, ...] = ()


def encode_messages(messages: Sequence[str]) -> str:
    raise FeatureNotImplementedError("sockjs.encode_messages")


def decode_packet(data: str) -> SockJSPacket:
    raise FeatureNotImplementedError("sockjs.decode_packet")
