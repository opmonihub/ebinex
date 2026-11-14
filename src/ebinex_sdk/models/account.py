from decimal import Decimal

from pydantic import Field

from ebinex_sdk.models.base import SDKModel
from ebinex_sdk.models.enums import AccountEnvironment


class Account(SDKModel):
    id: str
    environment: AccountEnvironment
    label: str | None = None


class Balance(SDKModel):
    account_id: str
    amount: Decimal
    currency: str


class Profile(SDKModel):
    id: str
    display_name: str | None = None
    email: str | None = Field(default=None, repr=False)
