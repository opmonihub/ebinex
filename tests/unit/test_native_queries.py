"""Synthetic HTTP responses exercise native services without broker access."""

import asyncio
from decimal import Decimal

import httpx
import pytest

from ebinex_sdk import (
    Account,
    AccountEnvironment,
    AuthenticationError,
    ClientConfig,
    Credentials,
    EbinexClient,
    OrderError,
    Session,
    TransportError,
)
from ebinex_sdk.models.readiness import ConnectionState
from ebinex_sdk.transports.http import HttpxTransport


def login_response(test_id: str = "synthetic-test-account") -> dict:
    return {
        "token": "synthetic-access-token",
        "user": {"id": "synthetic-principal", "email": "discard@example.invalid"},
        "accounts": [
            {
                "id": test_id,
                "userId": "synthetic-principal",
                "environment": "TEST",
                "userRole": "REGULAR",
            }
        ],
    }


def accounts_response() -> list[dict]:
    return [
        {
            "id": "synthetic-real-account",
            "environment": "REAL",
            "userRole": "REGULAR",
            "defaultCoinBalance": 0,
            "label": "discard private label",
        },
        {
            "id": "synthetic-test-account",
            "environment": "TEST",
            "userRole": "REGULAR",
            "defaultCoinBalance": 100,
            "label": "discard private label",
        },
        {
            "id": "synthetic-spot-account",
            "environment": "SPOT",
            "userRole": "REGULAR",
            "defaultCoinBalance": 0,
            "label": "discard private label",
        },
    ]


async def test_login_confirms_native_test_account_without_claiming_stomp_ready() -> None:
    paths = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path == "/auth/login":
            import json

            assert json.loads(request.content) == {
                "email": "demo@example.invalid",
                "password": "synthetic-password",
                "keepLoggedIn": False,
            }
            assert "Authorization" not in request.headers
            return httpx.Response(200, json=login_response())
        assert request.headers["Authorization"] == "Bearer synthetic-access-token"
        assert "accountId" not in request.headers
        return httpx.Response(200, json=accounts_response())

    config = ClientConfig()
    client = EbinexClient(http=HttpxTransport(config, transport=httpx.MockTransport(handler)))
    try:
        session = await client.auth.login(
            Credentials(email="demo@example.invalid", password="synthetic-password")
        )
        assert session.expires_at is None
        assert client._context.principal_id == "synthetic-principal"
        assert client._context.account.environment == AccountEnvironment.TEST
        assert not client.is_connected
        assert not client.readiness.orders_ready
        assert "discard" not in repr(session) + repr(client._context.account)
        assert paths == ["/auth/login", "/users/listAccounts"]
    finally:
        await client.disconnect()


async def test_login_rejects_unconfirmed_account_and_clears_partial_auth() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=login_response("different-account")
            if request.url.path == "/auth/login"
            else accounts_response(),
        )

    config = ClientConfig()
    client = EbinexClient(http=HttpxTransport(config, transport=httpx.MockTransport(handler)))
    try:
        with pytest.raises(AuthenticationError):
            await client.auth.login(Credentials(email="demo@example.invalid", password="fake"))
        assert client._context.session is None
        assert client._context.principal_id is None
        assert client._context.account is None
    finally:
        await client.disconnect()


async def test_accounts_query_requires_session_before_http() -> None:
    client = EbinexClient()
    with pytest.raises(AuthenticationError):
        await client.accounts.list()
    assert client._context._http is None


async def test_balance_preserves_decimal_and_rejects_old_generation() -> None:
    started, finish = asyncio.Event(), asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        started.set()
        await finish.wait()
        assert "accountId" not in request.headers
        return httpx.Response(
            200,
            content=(
                '[{"id":"synthetic-test-account","environment":"TEST",'
                '"userRole":"REGULAR","defaultCoinBalance":100.123456789}]'
            ),
        )

    config = ClientConfig()
    client = EbinexClient(http=HttpxTransport(config, transport=httpx.MockTransport(handler)))
    client._context.session = Session(access_token="synthetic-access-token")
    client._context.principal_id = "synthetic-principal"
    client._context.account = Account(id="synthetic-test-account", environment="TEST")
    try:
        task = asyncio.create_task(client.accounts.balance())
        await asyncio.wait_for(started.wait(), timeout=2)
        client._context.generation += 1
        finish.set()
        with pytest.raises(TransportError):
            await task
        balance = await client.accounts.balance()
        assert balance.amount == Decimal("100.123456789")
        assert balance.currency == "USD"
    finally:
        finish.set()
        await client.disconnect()


async def test_select_refuses_real_and_switch_during_an_attempt() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=accounts_response())

    config = ClientConfig()
    client = EbinexClient(http=HttpxTransport(config, transport=httpx.MockTransport(handler)))
    client._context.session = Session(access_token="synthetic-access-token")
    client._context.account = Account(id="synthetic-test-account", environment="TEST")
    try:
        with pytest.raises(AuthenticationError):
            await client.accounts.select("synthetic-real-account")
        client._context.active_attempts = 1
        with pytest.raises(OrderError):
            await client.accounts.select("synthetic-test-account")
        assert client._context.generation == 0
        assert client._context.account.environment == AccountEnvironment.TEST
    finally:
        await client.disconnect()


async def test_login_cannot_revive_a_closed_client_before_any_http_use() -> None:
    config = ClientConfig()
    transport = HttpxTransport(
        config,
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json=login_response() if request.url.path == "/auth/login" else accounts_response(),
            )
        ),
    )
    client = EbinexClient(http=transport)
    await client.disconnect()
    with pytest.raises(AuthenticationError):
        await client.auth.login(Credentials(email="demo@example.invalid", password="fake"))
    assert transport._client is None
    assert client.readiness.state == ConnectionState.CLOSED


async def test_malformed_environment_is_a_sanitized_transport_failure() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"id": "synthetic-account", "environment": ["TEST"]}])

    config = ClientConfig()
    client = EbinexClient(http=HttpxTransport(config, transport=httpx.MockTransport(handler)))
    client._context.session = Session(access_token="synthetic-access-token")
    try:
        with pytest.raises(TransportError):
            await client.accounts.list()
    finally:
        await client.disconnect()


@pytest.mark.parametrize("status", [200, 401])
async def test_account_revocation_removes_readiness_and_ready_state(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            json=[
                {
                    "id": "another-test-account",
                    "environment": "TEST",
                    "userRole": "REGULAR",
                    "defaultCoinBalance": 5,
                }
            ],
        )

    config = ClientConfig()
    client = EbinexClient(http=HttpxTransport(config, transport=httpx.MockTransport(handler)))
    client._context.session = Session(access_token="synthetic-access-token")
    client._context.account = Account(id="synthetic-test-account", environment="TEST")
    client._context.state = ConnectionState.READY
    try:
        with pytest.raises(AuthenticationError):
            await client.accounts.balance()
        assert not client.readiness.test_account_confirmed
        assert client.readiness.state == ConnectionState.AUTH_REQUIRED
        assert client._context.generation > 0
    finally:
        await client.disconnect()
