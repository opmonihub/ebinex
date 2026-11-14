"""Synthetic offline WebSocket transport contracts; no broker connection."""

import asyncio
import logging
import re
import traceback
from collections.abc import Mapping
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from pydantic import SecretStr

from ebinex_sdk import AuthenticationError, ClientConfig, TransportError


class SyntheticHTTP:
    def __init__(self, info: object = None) -> None:
        self.info = {"websocket": True} if info is None else info
        self.calls: list[tuple[str, str, Mapping[str, str] | None]] = []

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        **kwargs: Any,
    ) -> object:
        self.calls.append((method, path, params))
        return self.info

    async def close(self) -> None:
        pytest.fail("WebSocket transport must not close shared HTTP")


class SyntheticSocket:
    def __init__(self) -> None:
        self.messages: asyncio.Queue[str | bytes] = asyncio.Queue()
        self.sent: list[str] = []
        self.close_count = 0

    async def send(self, message: str) -> None:
        self.sent.append(message)

    async def recv(self) -> str | bytes:
        return await self.messages.get()

    async def close(self) -> None:
        self.close_count += 1


class SyntheticConnector:
    def __init__(self, socket: SyntheticSocket | None = None) -> None:
        self.socket = socket if socket is not None else SyntheticSocket()
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def __call__(self, uri: str, **kwargs: Any) -> SyntheticSocket:
        self.calls.append((uri, kwargs))
        return self.socket


async def test_constructor_is_offline_and_raw_messages_remain_for_codecs() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    http = SyntheticHTTP()
    connector = SyntheticConnector()
    transport = WebsocketsTransport(ClientConfig(), http, connector=connector)
    assert not http.calls
    assert not connector.calls
    await transport.connect(SecretStr("synthetic-token"))
    connector.socket.messages.put_nowait("o")
    assert await transport.receive() == "o"
    await transport.send('["CONNECT\\n\\n\\u0000"]')
    assert connector.socket.sent == ['["CONNECT\\n\\n\\u0000"]']
    await transport.close()
    await transport.close()
    assert connector.socket.close_count == 1


async def test_verified_info_and_websocket_urls_preserve_token_without_extra_credentials() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    http, connector = SyntheticHTTP(), SyntheticConnector()
    transport = WebsocketsTransport(ClientConfig(), http, connector=connector)
    token = SecretStr("synthetic+/=token")
    await transport.connect(token)
    method, path, params = http.calls[0]
    assert (method, path) == ("GET", "https://ws.ebinex.com/ws/info")
    assert params is not None
    assert params["authorization"] == token.get_secret_value()
    assert set(params) == {"authorization", "t"}
    assert params["t"].isdigit()
    uri, options = connector.calls[0]
    parsed = urlsplit(uri)
    assert (parsed.scheme, parsed.netloc) == ("wss", "ws.ebinex.com")
    assert re.fullmatch(r"/ws/[0-9]{3}/[a-z0-9]{8}/websocket", parsed.path)
    assert parse_qs(parsed.query) == {"authorization": [token.get_secret_value()]}
    assert options["ping_interval"] is None
    assert options["proxy"] is None
    assert "additional_headers" not in options
    assert "origin" not in options
    await transport.close()


@pytest.mark.parametrize(
    "base",
    [
        "https://user:synthetic-secret@ws.example/ws",
        "https://ws.example/ws?x=1",
        "https://ws.example/ws#part",
    ],
)
async def test_unsafe_base_is_rejected_before_sending_token(base: str) -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    http, connector = SyntheticHTTP(), SyntheticConnector()
    transport = WebsocketsTransport(
        ClientConfig(sockjs_base_url=base),
        http,
        connector=connector,
    )
    with pytest.raises(TransportError):
        await transport.connect(SecretStr("synthetic-token"))
    assert not http.calls
    assert not connector.calls
    await transport.close()


@pytest.mark.parametrize("info", [{}, {"websocket": False}, {"websocket": 1}, [], "secret"])
async def test_invalid_sockjs_info_does_not_attempt_socket(info: object) -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    connector = SyntheticConnector()
    transport = WebsocketsTransport(ClientConfig(), SyntheticHTTP(info), connector=connector)
    with pytest.raises(TransportError) as caught:
        await transport.connect(SecretStr("synthetic-token"))
    assert not connector.calls
    assert "synthetic-token" not in repr(caught.value)
    await transport.close()


async def test_empty_token_fails_before_info_request() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    http = SyntheticHTTP()
    transport = WebsocketsTransport(ClientConfig(), http, connector=SyntheticConnector())
    with pytest.raises(AuthenticationError):
        await transport.connect(SecretStr(""))
    assert not http.calls
    await transport.close()


async def test_send_receive_before_connect_and_after_close_fail_explicitly() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    transport = WebsocketsTransport(ClientConfig(), SyntheticHTTP(), connector=SyntheticConnector())
    for operation in (transport.send("x"), transport.receive()):
        with pytest.raises(TransportError):
            await operation
    await transport.close()
    with pytest.raises(TransportError):
        await transport.connect(SecretStr("synthetic-token"))


@pytest.mark.parametrize("message", [b"binary", b"\xff", "\ud800"])
async def test_nontext_or_invalid_unicode_send_is_rejected(message: Any) -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    connector = SyntheticConnector()
    transport = WebsocketsTransport(ClientConfig(), SyntheticHTTP(), connector=connector)
    await transport.connect(SecretStr("synthetic-token"))
    with pytest.raises(TransportError):
        await transport.send(message)
    assert not connector.socket.sent
    await transport.close()


@pytest.mark.parametrize("message", [b"binary", b"\xff", "\ud800"])
async def test_nontext_or_invalid_unicode_receive_is_rejected(message: Any) -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    connector = SyntheticConnector()
    transport = WebsocketsTransport(ClientConfig(), SyntheticHTTP(), connector=connector)
    await transport.connect(SecretStr("synthetic-token"))
    connector.socket.messages.put_nowait(message)
    with pytest.raises(TransportError):
        await transport.receive()
    await transport.close()


async def test_connection_error_and_debug_diagnostics_never_expose_private_data(
    caplog: pytest.LogCaptureFixture,
) -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    async def rejected(uri: str, **kwargs: Any) -> SyntheticSocket:
        logging.getLogger("websockets.client").debug("opening %s", uri)
        kwargs["logger"].debug("headers=%s", {"Authorization": "synthetic-secret"})
        raise OSError(uri)

    transport = WebsocketsTransport(ClientConfig(), SyntheticHTTP(), connector=rejected)
    access_token = SecretStr("synthetic-secret")
    with caplog.at_level(logging.DEBUG), pytest.raises(TransportError) as caught:
        await transport.connect(access_token)
    assert "synthetic-secret" not in caplog.text
    assert "synthetic-secret" not in "".join(traceback.format_exception(caught.value))
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    with caplog.at_level(logging.DEBUG, logger="websockets.client"):
        logging.getLogger("websockets.client").debug("unrelated socket")
    assert "unrelated socket" in caplog.text
    await transport.close()


async def test_close_cancels_inflight_open_and_rejects_late_socket() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    entered = asyncio.Event()
    socket = SyntheticSocket()

    async def late_socket(uri: str, **kwargs: Any) -> SyntheticSocket:
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            return socket  # Exercise a connector completing during close.

    transport = WebsocketsTransport(ClientConfig(), SyntheticHTTP(), connector=late_socket)
    pending = asyncio.create_task(transport.connect(SecretStr("synthetic-token")))
    await entered.wait()
    await transport.close()
    with pytest.raises((TransportError, asyncio.CancelledError)):
        await pending
    assert socket.close_count == 1


async def test_user_cancelled_open_closes_late_socket_and_preserves_cancellation() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    entered = asyncio.Event()
    socket = SyntheticSocket()

    async def late_socket(uri: str, **kwargs: Any) -> SyntheticSocket:
        entered.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            return socket

    transport = WebsocketsTransport(ClientConfig(), SyntheticHTTP(), connector=late_socket)
    pending = asyncio.create_task(transport.connect(SecretStr("synthetic-token")))
    await entered.wait()
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert socket.close_count == 1
    await transport.close()


async def test_connection_timeout_is_bounded_and_sanitized() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    entered = asyncio.Event()

    async def never_open(uri: str, **kwargs: Any) -> SyntheticSocket:
        entered.set()
        await asyncio.Event().wait()
        raise AssertionError("unreachable")

    transport = WebsocketsTransport(
        ClientConfig(connection_timeout=0.01),
        SyntheticHTTP(),
        connector=never_open,
    )
    with pytest.raises(TransportError):
        await transport.connect(SecretStr("synthetic-token"))
    assert entered.is_set()
    await transport.close()


async def test_close_cancels_pending_reader_without_leaving_internal_task() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    entered = asyncio.Event()

    class PendingRead(SyntheticSocket):
        async def recv(self) -> str:
            entered.set()
            await asyncio.Event().wait()
            return "unreachable"

    transport = WebsocketsTransport(
        ClientConfig(),
        SyntheticHTTP(),
        connector=SyntheticConnector(PendingRead()),
    )
    await transport.connect(SecretStr("synthetic-token"))
    pending = asyncio.create_task(transport.receive())
    await entered.wait()
    await transport.close()
    with pytest.raises(asyncio.CancelledError):
        await pending


async def test_socket_cleanup_failure_is_sanitized_and_shared() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    class BrokenClose(SyntheticSocket):
        async def close(self) -> None:
            await super().close()
            raise RuntimeError("synthetic-secret")

    socket = BrokenClose()
    transport = WebsocketsTransport(
        ClientConfig(),
        SyntheticHTTP(),
        connector=SyntheticConnector(socket),
    )
    await transport.connect(SecretStr("synthetic-token"))
    for _ in range(2):
        with pytest.raises(TransportError) as caught:
            await transport.close()
        assert caught.value.__context__ is None
        assert "synthetic-secret" not in repr(caught.value)
    assert socket.close_count == 1


async def test_send_timeout_closes_socket_without_retrying() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    class PendingSend(SyntheticSocket):
        async def send(self, message: str) -> None:
            self.sent.append(message)
            await asyncio.Event().wait()

    socket = PendingSend()
    transport = WebsocketsTransport(
        ClientConfig(request_timeout=0.01),
        SyntheticHTTP(),
        connector=SyntheticConnector(socket),
    )
    await transport.connect(SecretStr("synthetic-token"))
    with pytest.raises(TransportError):
        await asyncio.wait_for(transport.send("synthetic"), timeout=0.2)
    assert socket.sent == ["synthetic"]
    assert socket.close_count == 1
    await transport.close()


async def test_simultaneous_connect_and_readers_are_rejected_without_extra_dispatch() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    connector = SyntheticConnector()
    transport = WebsocketsTransport(ClientConfig(), SyntheticHTTP(), connector=connector)
    await transport.connect(SecretStr("synthetic-token"))
    with pytest.raises(TransportError):
        await transport.connect(SecretStr("synthetic-token"))
    assert len(connector.calls) == 1
    first_reader = asyncio.create_task(transport.receive())
    await asyncio.sleep(0)
    with pytest.raises(TransportError):
        await transport.receive()
    connector.socket.messages.put_nowait("h")
    assert await first_reader == "h"
    await transport.close()


def test_native_connector_never_follows_redirects_with_private_query() -> None:
    from ebinex_sdk.transports.websocket import _NoRedirectConnect

    attempt = _NoRedirectConnect("wss://synthetic.invalid/ws?authorization=synthetic-secret")
    failure = RuntimeError("synthetic redirect")
    assert attempt.process_redirect(failure) is failure


async def test_cancelled_close_waiter_does_not_abandon_socket_cleanup() -> None:
    from ebinex_sdk.transports.websocket import WebsocketsTransport

    entered, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()

    class SlowClose(SyntheticSocket):
        async def close(self) -> None:
            entered.set()
            await release.wait()
            finished.set()
            await super().close()

    socket = SlowClose()
    transport = WebsocketsTransport(
        ClientConfig(),
        SyntheticHTTP(),
        connector=SyntheticConnector(socket),
    )
    await transport.connect(SecretStr("synthetic-token"))
    pending = asyncio.create_task(transport.close())
    await entered.wait()
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    release.set()
    await transport.close()
    assert finished.is_set()
    assert socket.close_count == 1
