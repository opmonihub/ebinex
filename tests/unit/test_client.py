from decimal import Decimal

import pytest


async def test_failed_login_does_not_report_successful_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ebinex_sdk import Credentials, EbinexClient, FeatureNotImplementedError

    client = EbinexClient(Credentials(email="demo@example.com", password="password-for-test"))

    async def unavailable_login(credentials: Credentials) -> None:
        raise FeatureNotImplementedError("auth.login")

    monkeypatch.setattr(client.auth, "login", unavailable_login)
    with pytest.raises(FeatureNotImplementedError) as caught:
        await client.connect()

    assert caught.value.feature == "auth.login"
    assert not client.is_connected
    await client.disconnect()
    await client.disconnect()


async def test_order_without_explicit_opt_in_fails_before_connecting() -> None:
    from ebinex_sdk import Direction, EbinexClient, OrderError, OrderRequest

    client = EbinexClient()
    request = OrderRequest(
        symbol="IDXUSDT",
        direction=Direction.CALL,
        investment=Decimal("1"),
        timeframe="M1",
    )

    with pytest.raises(OrderError):
        await client.orders.place(request)

    assert not client.is_connected
