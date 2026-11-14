"""Pontos de implementação de frames STOMP; parsing incremental ainda pendente."""

from collections.abc import Mapping
from dataclasses import dataclass, field

from ebinex_sdk.exceptions import FeatureNotImplementedError


@dataclass(frozen=True)
class StompFrame:
    command: str
    headers: Mapping[str, str] = field(default_factory=dict)
    body: str = ""


def encode_frame(frame: StompFrame) -> str:
    raise FeatureNotImplementedError("stomp.encode_frame")


def decode_frames(data: str) -> tuple[StompFrame, ...]:
    raise FeatureNotImplementedError("stomp.decode_frames")
