from decimal import Decimal

from pydantic import Field

from ebinex_sdk.models.base import SDKModel
from ebinex_sdk.models.enums import Environment


class Account(SDKModel):
    id: str = Field(repr=False)
    environment: Environment
    label: str | None = Field(default=None, repr=False)


class Balance(SDKModel):
    account_id: str = Field(repr=False)
    amount: Decimal
    currency: str


class Profile(SDKModel):
    id: str = Field(repr=False)
    display_name: str | None = Field(default=None, repr=False)
    email: str | None = Field(default=None, repr=False)
