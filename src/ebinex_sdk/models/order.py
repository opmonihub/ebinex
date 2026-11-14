from datetime import UTC
from decimal import Decimal
from typing import Any

from pydantic import AwareDatetime, Field, field_validator

from ebinex_sdk.models.base import SDKModel
from ebinex_sdk.models.enums import Direction


class OrderTiming(SDKModel):
    signal_id: str = Field(min_length=1, repr=False)
    entry_at: AwareDatetime
    valid_until: AwareDatetime | None = None

    @field_validator("signal_id")
    @classmethod
    def signal_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Signal identity must not be blank")
        return value

    @field_validator("entry_at")
    @classmethod
    def target_is_m1_aligned(cls, value: AwareDatetime) -> AwareDatetime:
        value = value.astimezone(UTC)
        if value.second or value.microsecond:
            raise ValueError("Entry target must align with a UTC M1 boundary")
        return value

    @field_validator("valid_until")
    @classmethod
    def deadline_is_utc(cls, value: AwareDatetime | None) -> AwareDatetime | None:
        return value.astimezone(UTC) if value is not None else None


class OrderCorrelation(SDKModel):
    signal_id: str = Field(min_length=1, repr=False)
    client_order_id: str = Field(min_length=1, repr=False)
    generation: int = Field(default=0, ge=0)

    @field_validator("signal_id", "client_order_id")
    @classmethod
    def identity_is_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Correlation identity must not be blank")
        return value


class OrderRequest(SDKModel):
    symbol: str = Field(min_length=1)
    direction: Direction
    investment: Decimal = Field(gt=0, allow_inf_nan=False)
    timeframe: str = Field(min_length=1)
    mode: str = Field(default="OPTION", min_length=1)
    price: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)


class Order(SDKModel):
    id: str = Field(repr=False)
    status: str
    account_id: str = Field(repr=False)
    request: OrderRequest | None = None
    profit: Decimal | None = None
    correlation: OrderCorrelation | None = Field(default=None, repr=False)
    client_order_id: str | None = Field(default=None, repr=False)
    intended_entry_at: AwareDatetime | None = None
    accepted_entry_at: AwareDatetime | None = None
    accepted_duration: int | None = Field(default=None, gt=0)
    raw: dict[str, Any] = Field(default_factory=dict, repr=False)
