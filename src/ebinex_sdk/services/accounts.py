from ebinex_sdk.exceptions import FeatureNotImplementedError
from ebinex_sdk.models import Account, Balance, Profile
from ebinex_sdk.services._base import Service


class AccountService(Service):
    async def list(self) -> tuple[Account, ...]:
        raise FeatureNotImplementedError("accounts.list")

    async def select(self, account_id: str) -> Account:
        raise FeatureNotImplementedError("accounts.select")

    async def balance(self) -> Balance:
        raise FeatureNotImplementedError("accounts.balance")

    async def profile(self) -> Profile:
        raise FeatureNotImplementedError("accounts.profile")
