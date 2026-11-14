"""WebSocket I/O only; SockJS/STOMP framing belongs to protocols."""

import asyncio
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import Protocol, runtime_checkable
from urllib.parse import urlencode, urlsplit, urlunsplit

from pydantic import SecretStr
from websockets.asyncio.client import connect

from ebinex_sdk.config import ClientConfig
from ebinex_sdk.exceptions import AuthenticationError, TransportError
from ebinex_sdk.transports.http import HttpTransport


class WebSocketTransport(Protocol):
    async def connect(self, access_token: SecretStr) -> None: ...

    async def send(self, message: str) -> None: ...

    async def receive(self) -> str: ...

    async def close(self) -> None: ...


@runtime_checkable
class CheckedWebSocketTransport(Protocol):
    """Optional capability: validate synchronously under the normal send lock."""

    async def send_checked(self, message: str, check: Callable[[], None]) -> None: ...


class SocketConnection(Protocol):
    async def send(self, message: str) -> None: ...

    async def recv(self) -> str | bytes: ...

    async def close(self) -> None: ...


class SocketConnector(Protocol):
    def __call__(
        self,
        uri: str,
        *,
        open_timeout: float,
        close_timeout: float,
        ping_interval: None,
        max_queue: int,
        logger: logging.Logger,
        proxy: None,
    ) -> Awaitable[SocketConnection]: ...


_private_websocket_operation: ContextVar[bool] = ContextVar(
    "ebinex_private_websocket_operation", default=False
)


class _DiagnosticFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if _private_websocket_operation.get():
            record.msg = "SDK WebSocket diagnostic [redacted]"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


_diagnostic_filter = _DiagnosticFilter()
_logger = logging.getLogger("ebinex_sdk.websocket")


def _protect_dependency_logs() -> None:
    names = {"websockets", "websockets.client", "websockets.protocol", _logger.name}
    names.update(
        name for name in list(logging.Logger.manager.loggerDict) if name.startswith("websockets.")
    )
    for name in names:
        logging.getLogger(name).addFilter(_diagnostic_filter)


class _NoRedirectConnect(connect):
    def process_redirect(self, exc: Exception) -> Exception | str:
        return exc


async def _native_connector(
    uri: str,
    *,
    open_timeout: float,
    close_timeout: float,
    ping_interval: None,
    max_queue: int,
    logger: logging.Logger,
    proxy: None,
) -> SocketConnection:
    return await _NoRedirectConnect(
        uri,
        open_timeout=open_timeout,
        close_timeout=close_timeout,
        ping_interval=ping_interval,
        max_queue=max_queue,
        logger=logger,
        proxy=proxy,
    )


class WebsocketsTransport:
    """One lazy text socket, using a caller-owned, explicitly scoped HTTP pool."""

    def __init__(
        self,
        config: ClientConfig,
        http: HttpTransport,
        *,
        connector: SocketConnector | None = None,
    ) -> None:
        self._config = config
        self._http = http
        self._connector = connector if connector is not None else _native_connector
        self._socket: SocketConnection | None = None
        self._opening: asyncio.Task[None] | None = None
        self._receiving: asyncio.Task[str | bytes] | None = None
        self._sending: asyncio.Task[None] | None = None
        self._send_lock = asyncio.Lock()
        self._closed = False
        self._closing: asyncio.Task[None] | None = None

    def _socket_uri(self, access_token: SecretStr) -> str:
        base = urlsplit(str(self._config.sockjs_base_url))
        server = f"{secrets.randbelow(1000):03d}"
        session = "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(8))
        path = base.path.rstrip("/") + f"/{server}/{session}/websocket"
        return urlunsplit(
            (
                "wss" if base.scheme == "https" else "ws",
                base.netloc,
                path,
                urlencode({"authorization": access_token.get_secret_value()}),
                "",
            )
        )

    def _validate_base(self) -> None:
        base = urlsplit(str(self._config.sockjs_base_url))
        if (
            base.scheme not in {"http", "https"}
            or not base.hostname
            or base.username is not None
            or base.password is not None
            or base.query
            or base.fragment
            or "\\" in base.path
        ):
            raise TransportError("Invalid SockJS destination.")

    async def _establish(self, access_token: SecretStr) -> None:
        self._validate_base()
        # The info HTTP origin is an explicit allow-list entry on the shared pool.
        info = await self._http.request(
            "GET",
            str(self._config.sockjs_base_url).rstrip("/") + "/info",
            params={
                "authorization": access_token.get_secret_value(),
                "t": str(time.time_ns() // 1000000),
            },
        )
        if not isinstance(info, dict) or info.get("websocket") is not True:
            raise TransportError("SockJS WebSocket transport is unavailable.")
        socket = await self._connector(
            self._socket_uri(access_token),
            open_timeout=self._config.connection_timeout,
            close_timeout=self._config.request_timeout,
            ping_interval=None,
            max_queue=self._config.event_queue_size,
            logger=_logger,
            proxy=None,
        )
        current = asyncio.current_task()
        if self._closed or (current is not None and current.cancelling()):
            await socket.close()
            raise TransportError("WebSocket connection was interrupted.")
        self._socket = socket

    async def connect(self, access_token: SecretStr) -> None:
        _protect_dependency_logs()
        marker = _private_websocket_operation.set(True)
        error: TransportError | AuthenticationError | None = None
        try:
            if self._closed:
                raise TransportError("WebSocket transport is closed.")
            if self._opening is not None or self._socket is not None:
                raise TransportError("WebSocket connection is already active.")
            if not access_token.get_secret_value():
                raise AuthenticationError("An access token is required for WebSocket.")
            self._opening = asyncio.create_task(self._establish(access_token))
            try:
                async with asyncio.timeout(self._config.connection_timeout):
                    await self._opening
                if self._closed:
                    error = TransportError("WebSocket transport is closed.")
            except asyncio.CancelledError:
                await self._discard_socket()
                raise
            except AuthenticationError:
                error = AuthenticationError("WebSocket authentication was refused.")
            except Exception:
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    await self._discard_socket()
                    raise asyncio.CancelledError() from None
                error = TransportError("WebSocket connection failed.")
            finally:
                self._opening = None
        finally:
            _private_websocket_operation.reset(marker)
        if error is not None:
            raise error

    async def _discard_socket(self) -> None:
        socket, self._socket = self._socket, None
        if socket is not None:
            try:
                await socket.close()
            except Exception:
                pass  # The original sanitized I/O error remains authoritative.

    def _get_socket(self) -> SocketConnection:
        if self._closed or self._socket is None:
            raise TransportError("WebSocket is not connected.")
        return self._socket

    async def send(self, message: str) -> None:
        await self.send_checked(message, lambda: None)

    async def send_checked(self, message: str, check: Callable[[], None]) -> None:
        _protect_dependency_logs()
        marker = _private_websocket_operation.set(True)
        error: TransportError | None = None
        try:
            if not isinstance(message, str):
                raise TransportError("WebSocket requires text messages.")
            try:
                message.encode("utf-8")
            except UnicodeError:
                error = TransportError("WebSocket message is not valid UTF-8.")
            if error is None:
                async with self._send_lock:
                    socket = self._get_socket()
                    validated = False

                    async def send_operation() -> None:
                        nonlocal validated
                        check()
                        validated = True
                        # No scheduling handoff between final validation and invoking I/O.
                        await socket.send(message)

                    self._sending = asyncio.create_task(send_operation())
                    try:
                        async with asyncio.timeout(self._config.request_timeout):
                            await self._sending
                    except asyncio.CancelledError:
                        await self._discard_socket()
                        raise
                    except Exception:
                        if not validated:
                            raise
                        error = TransportError("WebSocket send failed; its outcome may be unknown.")
                        await self._discard_socket()
                    finally:
                        self._sending = None
        finally:
            _private_websocket_operation.reset(marker)
        if error is not None:
            raise error

    async def receive(self) -> str:
        _protect_dependency_logs()
        marker = _private_websocket_operation.set(True)
        error: TransportError | None = None
        result: str | bytes = ""
        try:
            socket = self._get_socket()
            if self._receiving is not None:
                raise TransportError("WebSocket already has an active reader.")
            self._receiving = asyncio.create_task(socket.recv())
            try:
                result = await self._receiving
                if not isinstance(result, str):
                    error = TransportError("WebSocket requires text messages.")
                else:
                    result.encode("utf-8")
            except asyncio.CancelledError:
                raise
            except Exception:
                error = TransportError("WebSocket receive failed.")
            finally:
                self._receiving = None
            if error is not None:
                await self._discard_socket()
        finally:
            _private_websocket_operation.reset(marker)
        if error is not None:
            raise error
        assert isinstance(result, str)
        return result

    async def _close_resources(self) -> None:
        for task in (self._opening, self._receiving, self._sending):
            if task is not None and not task.done():
                task.cancel()
        pending = [
            task for task in (self._opening, self._receiving, self._sending) if task is not None
        ]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        socket, self._socket = self._socket, None
        error: TransportError | None = None
        if socket is not None:
            try:
                await socket.close()
            except Exception:
                error = TransportError("WebSocket cleanup failed.")
        if error is not None:
            raise error

    async def close(self) -> None:
        _protect_dependency_logs()
        marker = _private_websocket_operation.set(True)
        try:
            self._closed = True
            if self._closing is None:
                self._closing = asyncio.create_task(self._close_resources())
            await asyncio.shield(self._closing)
        finally:
            _private_websocket_operation.reset(marker)
