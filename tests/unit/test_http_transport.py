"""Offline contracts for the concrete HTTP transport; all responses are synthetic."""

import asyncio
import logging
import traceback
from decimal import Decimal
from typing import Any

import httpx
import pytest

from ebinex_sdk.config import ClientConfig
from ebinex_sdk.exceptions import AuthenticationError, TransportError
from ebinex_sdk.transports import http as http_module


def make_transport(handler: Any, **config: Any) -> Any:
    return http_module.HttpxTransport(
        ClientConfig(**config), transport=httpx.MockTransport(handler)
    )


async def test_requests_preserve_decimal_and_use_ephemeral_headers_and_timeouts() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b'{"amount": 9007199254740993.123456789, "count": 2}')

    transport = make_transport(handle, request_timeout=4, connection_timeout=2)
    assert seen == []
    result = await transport.request(
        "POST",
        "/login",
        params={"mode": "test"},
        payload={"password": "synthetic-password"},
        headers={"Authorization": "Bearer synthetic-token"},
    )
    await transport.request("GET", "/symbols")
    assert result == {"amount": Decimal("9007199254740993.123456789"), "count": 2}
    assert seen[0].url == "https://api.ebinex.com/login?mode=test"
    assert seen[0].content == b'{"password":"synthetic-password"}'
    assert seen[0].headers["Authorization"] == "Bearer synthetic-token"
    assert "Authorization" not in seen[1].headers
    assert seen[0].extensions["timeout"] == {"connect": 2, "read": 4, "write": 4, "pool": 4}
    await transport.close()
    await transport.close()
    with pytest.raises(TransportError):
        await transport.request("GET", "/symbols")


@pytest.mark.parametrize(
    "status,error",
    [
        (401, AuthenticationError),
        (403, AuthenticationError),
        (429, "RateLimitError"),
        (500, TransportError),
        (302, TransportError),
    ],
)
async def test_status_errors_are_typed_and_never_include_response_data(
    status: int,
    error: type[Exception] | str,
) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            status,
            content=b"synthetic-secret",
            headers={"Location": "https://other.invalid/?secret=synthetic-secret"},
        )

    transport = make_transport(handle)
    error_type = getattr(http_module, error) if isinstance(error, str) else error
    private_path = "/auth?token=synthetic-secret"
    private_payload = {"password": "synthetic-secret"}
    with pytest.raises(error_type) as caught:
        await transport.request("POST", private_path, payload=private_payload)
    assert calls == 1
    assert "synthetic-secret" not in "".join(traceback.format_exception(caught.value))
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    assert not hasattr(caught.value, "request")
    assert not hasattr(caught.value, "response")
    await transport.close()


@pytest.mark.parametrize("body", [b"not-json synthetic-secret", b'{"x": NaN}', b'{"x": Infinity}'])
async def test_invalid_json_is_sanitized(body: bytes) -> None:
    transport = make_transport(lambda request: httpx.Response(200, content=body))
    with pytest.raises(http_module.InvalidResponseError) as caught:
        await transport.request("GET", "/symbols")
    assert caught.value.__context__ is None
    assert "synthetic-secret" not in repr(caught.value)
    await transport.close()


async def test_empty_success_response_is_none() -> None:
    transport = make_transport(lambda request: httpx.Response(204))
    assert await transport.request("DELETE", "/synthetic") is None
    await transport.close()


@pytest.mark.parametrize(
    "error_type", [httpx.ReadTimeout, httpx.ConnectError, httpx.RemoteProtocolError]
)
async def test_network_failures_are_sanitized_and_not_retried(
    error_type: type[httpx.RequestError],
) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise error_type("synthetic-secret", request=request)

    transport = make_transport(handle)
    private_path = "/synthetic-secret"
    private_payload = {"token": "synthetic-secret"}
    with pytest.raises(TransportError) as caught:
        await transport.request("POST", private_path, payload=private_payload)
    assert calls == 1
    assert "synthetic-secret" not in "".join(traceback.format_exception(caught.value))
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    await transport.close()


@pytest.mark.parametrize(
    "path",
    [
        "https://other.invalid/",
        "//other.invalid/path",
        "///other.invalid",
        "https://user:synthetic-secret@api.ebinex.com/",
        "\\\\other.invalid/path",
        "\n/auth",
    ],
)
async def test_rejects_unsafe_destinations_before_dispatch(path: str) -> None:
    calls = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    transport = make_transport(handle)
    with pytest.raises(TransportError):
        await transport.request("GET", path, headers={"Authorization": "Bearer synthetic-token"})
    assert calls == 0
    await transport.close()


async def test_diagnostics_redact_httpx_and_httpcore_even_at_debug(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        for name in (
            "httpx",
            "httpcore.connection",
            "httpcore.http11",
            "httpcore.http2",
            "httpcore.proxy",
            "httpcore.socks",
        ):
            logging.getLogger(name).debug("headers=%s body=%s", request.headers, request.content)
        return httpx.Response(200, json={"ok": True})

    transport = make_transport(handle)
    with caplog.at_level(logging.DEBUG):
        await transport.request(
            "POST",
            "/synthetic-secret?password=synthetic-secret",
            headers={"Authorization": "Bearer synthetic-secret"},
            payload={"token": "synthetic-secret"},
        )
    assert caplog.records
    assert "synthetic-secret" not in caplog.text
    assert all("synthetic-secret" not in repr(record.args) for record in caplog.records)
    with caplog.at_level(logging.DEBUG, logger="httpx"):
        logging.getLogger("httpx").debug("unrelated HTTP client diagnostic")
    assert "unrelated HTTP client diagnostic" in caplog.text
    await transport.close()


async def test_cancelled_request_releases_response_and_client_can_close() -> None:
    entered = asyncio.Event()

    async def handle(request: httpx.Request) -> httpx.Response:
        entered.set()
        await asyncio.Event().wait()
        return httpx.Response(200, json={})

    transport = make_transport(handle)
    pending = asyncio.create_task(transport.request("GET", "/symbols"))
    await entered.wait()
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    await transport.close()


async def test_close_is_shared_and_finishes_when_waiter_is_cancelled() -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()

    class SlowClose(httpx.MockTransport):
        async def aclose(self) -> None:
            entered.set()
            await release.wait()
            finished.set()

    transport = http_module.HttpxTransport(
        ClientConfig(), transport=SlowClose(lambda r: httpx.Response(204))
    )
    closer = asyncio.create_task(transport.close())
    await entered.wait()
    closer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await closer
    release.set()
    await transport.close()
    assert finished.is_set()


async def test_concurrent_requests_create_one_lazy_client_and_close_it_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created = 0
    closed = 0
    real_client = httpx.AsyncClient

    def create_client(**kwargs: Any) -> httpx.AsyncClient:
        nonlocal created
        created += 1
        return real_client(**kwargs)

    class CountClose(httpx.MockTransport):
        async def aclose(self) -> None:
            nonlocal closed
            closed += 1

    monkeypatch.setattr(http_module.httpx, "AsyncClient", create_client)
    transport = http_module.HttpxTransport(
        ClientConfig(), transport=CountClose(lambda r: httpx.Response(200, json={"ok": True}))
    )
    assert created == 0
    results = await asyncio.gather(*(transport.request("GET", "/symbols") for _ in range(10)))
    assert results == [{"ok": True}] * 10
    assert created == 1
    await asyncio.gather(transport.close(), transport.close())
    assert closed == 1


async def test_cleanup_errors_are_sanitized_without_exception_context(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class BrokenClose(httpx.MockTransport):
        async def aclose(self) -> None:
            logging.getLogger("httpcore.connection").debug("synthetic-secret")
            raise RuntimeError("synthetic-secret")

    transport = http_module.HttpxTransport(
        ClientConfig(), transport=BrokenClose(lambda r: httpx.Response(204))
    )
    with caplog.at_level(logging.DEBUG), pytest.raises(TransportError) as caught:
        await transport.close()
    assert caught.value.__context__ is None
    assert caught.value.__cause__ is None
    assert "synthetic-secret" not in repr(caught.value)
    assert "synthetic-secret" not in caplog.text


async def test_cancellation_after_response_headers_closes_stream() -> None:
    entered = asyncio.Event()
    closed = asyncio.Event()

    class PendingBody(httpx.AsyncByteStream):
        async def __aiter__(self) -> Any:
            entered.set()
            await asyncio.Event().wait()
            yield b"{}"

        async def aclose(self) -> None:
            closed.set()

    transport = make_transport(lambda r: httpx.Response(200, stream=PendingBody()))
    pending = asyncio.create_task(transport.request("GET", "/symbols"))
    await entered.wait()
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert closed.is_set()
    await transport.close()


async def test_response_cookies_are_not_replayed_implicitly() -> None:
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200, json={}, headers={"Set-Cookie": "session=synthetic-secret; Path=/"}
        )

    transport = make_transport(handle)
    await transport.request("POST", "/login")
    await transport.request("GET", "/symbols")
    assert "Cookie" not in seen[1].headers
    await transport.close()


async def test_shared_pool_can_explicitly_allow_sockjs_origin_only() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.host)
        return httpx.Response(200, json={"websocket": True})

    transport = http_module.HttpxTransport(
        ClientConfig(),
        transport=httpx.MockTransport(handler),
        allowed_origins=("https://ws.ebinex.com",),
    )
    try:
        assert await transport.request("GET", "https://ws.ebinex.com/ws/info") == {
            "websocket": True
        }
        with pytest.raises(TransportError):
            await transport.request("GET", "https://another.invalid/ws/info")
        assert seen == ["ws.ebinex.com"]
    finally:
        await transport.close()


@pytest.mark.parametrize("code", ["Invalid2faCodeException", "CaptchaRequired"])
async def test_auth_challenge_requires_intervention_without_echoing_backend_body(code: str) -> None:
    from ebinex_sdk import InterventionRequiredError

    transport = make_transport(
        lambda request: httpx.Response(
            403, json={"errorCode": code, "message": "synthetic-private-backend-message"}
        )
    )
    try:
        with pytest.raises(InterventionRequiredError) as caught:
            await transport.request("POST", "/auth/login")
        assert "synthetic-private" not in str(caught.value)
        assert caught.value.__context__ is None
    finally:
        await transport.close()
