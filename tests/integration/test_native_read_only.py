"""Explicitly opted-in SDK query verification; never submits an order."""

import os
from decimal import Decimal

import pytest

from ebinex_sdk import AccountEnvironment, Credentials, EbinexClient

pytestmark = pytest.mark.integration


async def test_native_login_test_balance_and_inventory() -> None:
    email = os.environ.get("EBINEX_EMAIL")
    password = os.environ.get("EBINEX_PASSWORD")
    if not email or not password:
        pytest.skip("Explicit process credentials required; no .env is loaded.")
    if os.environ.get("EBINEX_ENVIRONMENT", "TEST") != "TEST":
        pytest.fail("Native verification only supports TEST.")
    client = EbinexClient()
    try:
        await client.auth.login(Credentials(email=email, password=password))
        assert client._context.account is not None
        assert client._context.account.environment == AccountEnvironment.TEST
        assert isinstance((await client.accounts.balance()).amount, Decimal)
        inventory = await client.market.list_assets(mode=None)
        assert inventory
        assert not client.readiness.orders_ready
    finally:
        await client.market._stop_refresh()
        await client.disconnect()
