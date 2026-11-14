"""Shared, lazy HTTPX transport with explicit headers and sanitized diagnostics."""

import asyncio
import json
import logging
from collections.abc import Mapping
from contextvars import ContextVar
from decimal import Decimal
from typing import Any, NoReturn, Protocol

import httpx

from ebinex_sdk.config import ClientConfig
from ebinex_sdk.exceptions import AuthenticationError, InterventionRequiredError, TransportError


class RateLimitError(TransportError):
    """The HTTP server refused the request because of rate limiting."""


class InvalidResponseError(TransportError):
    """The HTTP server returned an invalid JSON response."""


class HttpTransport(Protocol):
    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        payload: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any: ...

    async def close(self) -> None: ...


_private_http_operation: ContextVar[bool] = ContextVar(
    "ebinex_private_http_operation", default=False
)


class _DiagnosticFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if _private_http_operation.get():
            # Redact the record before ANY handler receives it, including handlers
            # attached directly to the dependency's logger. Never format raw args.
            record.msg = "SDK HTTP diagnostic [redacted]"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True


_diagnostic_filter = _DiagnosticFilter()


def _protect_dependency_logs() -> None:
    # Logger filters do not propagate to children. Cover HTTPX and all standard
    # HTTPCore emitters, plus any existing extension loggers in these namespaces.
    names = {
        "httpx",
        "httpcore",
        "httpcore.connection",
        "httpcore.http11",
        "httpcore.http2",
        "httpcore.proxy",
        "httpcore.socks",
    }
    names.update(
        name
        for name in list(logging.Logger.manager.loggerDict)
        if name.startswith(("httpx.", "httpcore."))
    )
    for name in names:
        logging.getLogger(name).addFilter(_diagnostic_filter)


def _reject_json_constant(value: str) -> NoReturn:
    raise ValueError("Non-finite JSON number")


def _requires_intervention(content: bytes) -> bool:
    # The active public client extracts errorCode/code/error[0]. Never retain or
    # echo the message. A new CAPTCHA discriminator fails closed for intervention;
    # this is classification only, not a claimed solution to a server challenge.
    if len(content) > 65536:
        return False
    try:
        document = json.loads(content)
    except (ValueError, UnicodeError, RecursionError):
        return False
    if not isinstance(document, dict):
        return False
    code = document.get("errorCode", document.get("code"))
    if code is None and isinstance(document.get("error"), list) and document["error"]:
        code = document["error"][0]
    return (
        isinstance(code, str)
        and len(code) <= 100
        and (code == "Invalid2faCodeException" or "captcha" in code.lower())
    )


class HttpxTransport:
    """Own one lazy client; construction performs no I/O.

    The optional low-level transport is owned and closed by this instance.
    Headers are explicit per request. Redirects and retries are never enabled.
    Instances are intended for one asyncio event loop.
    """

    def __init__(
        self,
        config: ClientConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        allowed_origins: tuple[str, ...] = (),
    ) -> None:
        self._config = config
        self._transport = transport
        self._allowed_origins: frozenset[tuple[str, str, int | None]] = frozenset(
            (url.scheme, url.host, url.port)
            for url in map(httpx.URL, allowed_origins)
            if url.scheme in {"http", "https"} and url.host and not url.userinfo
        )
        self._client: httpx.AsyncClient | None = None
        self._closed = False
        self._close_task: asyncio.Task[None] | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._closed:
            raise TransportError("HTTP transport is closed.")
        if self._client is None:
            # No await between checking and assigning: concurrent tasks share the
            # same client without a constructor-side lock or partially open pool.
            self._client = httpx.AsyncClient(
                transport=self._transport,
                timeout=httpx.Timeout(
                    self._config.request_timeout,
                    connect=self._config.connection_timeout,
                ),
                follow_redirects=False,
                trust_env=False,
            )
        return self._client

    def _resolve_url(self, path: str) -> httpx.URL:
        error: TransportError | None = None
        url: httpx.URL | None = None
        try:
            if (
                path.startswith("//")
                or "\\" in path
                or any(ord(c) <= 32 or ord(c) == 127 for c in path)
            ):
                raise ValueError("Unsafe path")
            base = httpx.URL(str(self._config.http_base_url))
            url = base.join(path)
            allowed = {(base.scheme, base.host, base.port)} | self._allowed_origins
            if (
                (url.scheme, url.host, url.port) not in allowed
                or url.userinfo
                or base.userinfo
                or url.fragment
            ):
                raise ValueError("Unsafe origin")
        except (httpx.InvalidURL, ValueError, TypeError):
            error = TransportError("Invalid HTTP request destination.")
        if error is not None:
            raise error
        assert url is not None
        return url

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None = None,
        payload: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        _protect_dependency_logs()
        token = _private_http_operation.set(True)
        try:
            return await self._request(
                method, path, params=params, payload=payload, headers=headers
            )
        finally:
            _private_http_operation.reset(token)

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, str] | None,
        payload: Mapping[str, Any] | None,
        headers: Mapping[str, str] | None,
    ) -> Any:
        url = self._resolve_url(path)
        error: TransportError | AuthenticationError | None = None
        response: httpx.Response | None = None
        try:
            client = self._get_client()
            # Construct separately from the client so neither authentication headers
            # nor cookies from prior responses can be silently replayed.
            request = httpx.Request(
                method,
                url,
                params=params,
                json=payload,
                headers=headers,
                extensions={
                    "timeout": httpx.Timeout(
                        self._config.request_timeout,
                        connect=self._config.connection_timeout,
                    ).as_dict()
                },
            )
            response = await client.send(request, follow_redirects=False)
        except httpx.TimeoutException:
            error = TransportError("HTTP request timed out; its outcome may be unknown.")
        except (httpx.HTTPError, OSError, ValueError, TypeError, RuntimeError):
            error = TransportError("HTTP request failed; its outcome may be unknown.")
        # Raise outside except so even __context__ cannot expose HTTPX's request,
        # response, private URL, headers, body, or original exception text.
        if error is not None:
            raise error
        assert response is not None
        if response.status_code >= 400 and _requires_intervention(response.content):
            raise InterventionRequiredError(
                "Authentication challenge requires explicit intervention."
            )
        if response.status_code in (401, 403):
            raise AuthenticationError("HTTP authentication was refused.")
        if response.status_code == 429:
            raise RateLimitError("HTTP rate limit reached.")
        if not 200 <= response.status_code < 300:
            raise TransportError(f"HTTP request failed with status {response.status_code}.")
        if response.status_code in (204, 205):
            return None
        result: Any = None
        try:
            result = json.loads(
                response.content,
                parse_float=Decimal,
                parse_constant=_reject_json_constant,
            )
        except (ValueError, UnicodeError, RecursionError):
            error = InvalidResponseError("HTTP response is not valid JSON.")
        if error is not None:
            raise error
        return result

    async def _close_resources(self) -> None:
        token = _private_http_operation.set(True)
        error: TransportError | None = None
        try:
            if self._client is not None:
                await self._client.aclose()
            elif self._transport is not None:
                await self._transport.aclose()
        except Exception:
            error = TransportError("HTTP transport cleanup failed.")
        finally:
            _private_http_operation.reset(token)
        if error is not None:
            raise error

    async def close(self) -> None:
        self._closed = True
        if self._close_task is None:
            _protect_dependency_logs()
            self._close_task = asyncio.create_task(self._close_resources())
        # Cancellation of a waiter must not abandon the pool halfway through close.
        await asyncio.shield(self._close_task)
