from decimal import Decimal

import pytest


async def test_unimplemented_login_does_not_report_successful_connection() -> None:
    from ebinex_sdk import Credentials, EbinexClient, FeatureNotImplementedError

    client = EbinexClient(Credentials(email="demo@example.com", password="password-for-test"))
    with pytest.raises(FeatureNotImplementedError) as caught:
        await client.connect()

    assert caught.value.feature == "auth.login"
    assert not client.is_connected
    await client.disconnect()
    await client.disconnect()


async def test_unimplemented_order_does_not_produce_a_fake_broker_id() -> None:
    from ebinex_sdk import Direction, EbinexClient, FeatureNotImplementedError, OrderRequest

    client = EbinexClient()
    request = OrderRequest(
        symbol="IDXUSDT",
        direction=Direction.CALL,
        investment=Decimal("1"),
        timeframe="M1",
    )

    with pytest.raises(FeatureNotImplementedError) as caught:
        await client.orders.place(request)

    assert caught.value.feature == "orders.place"
    assert not client.is_connected
