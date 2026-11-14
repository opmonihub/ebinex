"""Configuração explícita; a biblioteca não lê arquivos ou variáveis de ambiente."""

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr

from ebinex_sdk.models.enums import AccountEnvironment


class ClientConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    http_base_url: HttpUrl = HttpUrl("https://api.ebinex.com")
    sockjs_base_url: HttpUrl = HttpUrl("https://ws.ebinex.com/ws")
    environment: AccountEnvironment = AccountEnvironment.TEST
    request_timeout: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    connection_timeout: float = Field(default=30.0, gt=0, allow_inf_nan=False)


class Credentials(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    email: str = Field(min_length=1, repr=False)
    password: SecretStr = Field(repr=False)
    code_2fa: SecretStr | None = Field(default=None, repr=False)
    captcha_code: SecretStr | None = Field(default=None, repr=False)
