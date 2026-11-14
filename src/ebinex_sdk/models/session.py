from pydantic import AwareDatetime, Field, SecretStr

from ebinex_sdk.models.base import SDKModel


class Session(SDKModel):
    access_token: SecretStr = Field(repr=False)
    expires_at: AwareDatetime | None = None
