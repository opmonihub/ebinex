from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError


def test_credentials_and_session_do_not_expose_secrets_in_representations() -> None:
    from ebinex_sdk import Credentials, Session

    credentials = Credentials(email="demo@example.com", password="password-for-test")
    session = Session(access_token="token-for-test")

    for text in (repr(credentials), str(credentials), credentials.model_dump_json()):
        assert "password-for-test" not in text
    for text in (repr(session), str(session), session.model_dump_json()):
        assert "token-for-test" not in text


def test_credentials_validation_error_does_not_render_raw_secrets() -> None:
    from ebinex_sdk import Credentials

    with pytest.raises(ValidationError) as caught:
        Credentials(password="synthetic-password", captcha_code="synthetic-captcha")

    error = str(caught.value)
    assert "synthetic-password" not in error
    assert "synthetic-captcha" not in error


def test_session_validation_error_does_not_render_invalid_token_bytes() -> None:
    from ebinex_sdk import Session

    with pytest.raises(ValidationError) as caught:
        Session(access_token=b"synthetic-token\xff")

    assert "synthetic-token" not in str(caught.value)


@pytest.mark.parametrize("amount", ["0", "-1", "NaN", "Infinity"])
def test_order_rejects_nonpositive_or_nonfinite_investment(amount: str) -> None:
    from ebinex_sdk import Direction, OrderRequest

    with pytest.raises(ValidationError):
        OrderRequest(
            symbol="IDXUSDT",
            direction=Direction.CALL,
            investment=Decimal(amount),
            timeframe="M1",
        )


def test_candle_rejects_ambiguous_timestamp_without_timezone() -> None:
    from ebinex_sdk import Candle

    with pytest.raises(ValidationError):
        Candle(
            symbol="IDXUSDT",
            timeframe="M1",
            timestamp=datetime(2026, 11, 13, 15),
            open=Decimal("1"),
            high=Decimal("2"),
            low=Decimal("1"),
            close=Decimal("2"),
            volume=Decimal("1"),
        )


def test_candle_preserves_decimal_precision_and_instant() -> None:
    from ebinex_sdk import Candle

    candle = Candle(
        symbol="IDXUSDT",
        timeframe="M1",
        timestamp=datetime(2026, 11, 13, 15, tzinfo=UTC),
        open=Decimal("3000.123456789"),
        high=Decimal("3001.123456789"),
        low=Decimal("2999.123456789"),
        close=Decimal("3000.123456789"),
        volume=Decimal("0.000000001"),
    )

    assert candle.close == Decimal("3000.123456789")
    assert candle.volume == Decimal("0.000000001")
    assert candle.timestamp.isoformat() == "2026-11-13T15:00:00+00:00"
