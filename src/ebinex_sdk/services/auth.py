from ebinex_sdk.config import Credentials
from ebinex_sdk.exceptions import FeatureNotImplementedError
from ebinex_sdk.models import Session
from ebinex_sdk.services._base import Service


class AuthService(Service):
    async def login(self, credentials: Credentials) -> Session:
        raise FeatureNotImplementedError("auth.login")

    async def logout(self) -> None:
        raise FeatureNotImplementedError("auth.logout")
