"""Contrato de I/O; o enquadramento SockJS/STOMP pertence a protocols."""

from typing import Protocol

from pydantic import SecretStr


class WebSocketTransport(Protocol):
    async def connect(self, access_token: SecretStr) -> None: ...

    async def send(self, message: str) -> None: ...

    async def receive(self) -> str: ...

    async def close(self) -> None: ...
