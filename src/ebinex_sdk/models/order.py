from decimal import Decimal
from typing import Any

from pydantic import Field

from ebinex_sdk.models.base import SDKModel
from ebinex_sdk.models.enums import Direction


class OrderRequest(SDKModel):
    symbol: str = Field(min_length=1)
    direction: Direction
    investment: Decimal = Field(gt=0, allow_inf_nan=False)
    timeframe: str = Field(min_length=1)
    mode: str = Field(default="OPTION", min_length=1)
    price: Decimal | None = Field(default=None, gt=0, allow_inf_nan=False)


class Order(SDKModel):
    id: str
    status: str
    account_id: str
    request: OrderRequest | None = None
    profit: Decimal | None = None
    raw: dict[str, Any] = Field(default_factory=dict, repr=False)
