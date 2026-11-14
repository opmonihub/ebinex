"""Configuração explícita; a biblioteca não lê arquivos ou variáveis de ambiente."""

import os
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, SecretStr, model_validator

from ebinex_sdk.models.enums import AccountEnvironment


class ProtectedStorageConfig(BaseModel):
    """Explicit paths only; the store must also verify resolved paths and permissions."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    data_directory: Path = Field(repr=False)
    key_file: Path = Field(repr=False)

    @model_validator(mode="after")
    def key_is_external(self) -> Self:
        data = os.path.normcase(os.path.abspath(self.data_directory))
        key = os.path.normcase(os.path.abspath(self.key_file))
        try:
            inside = os.path.commonpath((data, key)) == data
        except ValueError:
            inside = False  # Different Windows drives are disjoint.
        if inside:
            raise ValueError("Storage key must be outside the data directory")
        return self


class AuthPersistenceConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    enabled: bool = False
    storage: ProtectedStorageConfig | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def enabled_requires_storage(self) -> Self:
        if self.enabled and self.storage is None:
            raise ValueError("Authentication persistence requires protected storage")
        return self


class OrderJournalConfig(BaseModel):
    """No in-memory fallback: an absent protected store disables order readiness."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    storage: ProtectedStorageConfig | None = Field(default=None, repr=False)


class ClientConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    http_base_url: HttpUrl = HttpUrl("https://api.ebinex.com")
    sockjs_base_url: HttpUrl = HttpUrl("https://ws.ebinex.com/ws")
    environment: AccountEnvironment = AccountEnvironment.TEST
    enable_test_orders: bool = Field(default=False, strict=True)
    request_timeout: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    connection_timeout: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    auth_persistence: AuthPersistenceConfig = Field(default_factory=AuthPersistenceConfig)
    order_journal: OrderJournalConfig = Field(default_factory=OrderJournalConfig)
    asset_cache_ttl: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    balance_cache_ttl: float = Field(default=5.0, gt=0, allow_inf_nan=False)
    clock_sample_ttl: float = Field(default=10.0, gt=0, allow_inf_nan=False)
    clock_uncertainty_budget: float = Field(default=0.5, gt=0, allow_inf_nan=False)
    transport_budget: float = Field(default=1.0, gt=0, allow_inf_nan=False)
    entry_cutoff: float = Field(default=5.0, ge=5, allow_inf_nan=False)
    max_pending_signals: int = Field(default=32, gt=0, strict=True)
    event_queue_size: int = Field(default=256, gt=0, strict=True)
    auth_retry_limit: int = Field(default=3, gt=0, strict=True)
    retry_initial_delay: float = Field(default=0.25, gt=0, allow_inf_nan=False)
    retry_max_delay: float = Field(default=30.0, gt=0, allow_inf_nan=False)
    retry_jitter: float = Field(default=0.25, gt=0, le=1, allow_inf_nan=False)

    @model_validator(mode="after")
    def retry_budget_is_ordered(self) -> Self:
        if self.retry_initial_delay > self.retry_max_delay:
            raise ValueError("Initial retry delay exceeds the retry maximum")
        return self


class Credentials(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    email: str = Field(min_length=1, repr=False)
    password: SecretStr = Field(repr=False)
    code_2fa: SecretStr | None = Field(default=None, repr=False)
    captcha_code: SecretStr | None = Field(default=None, repr=False)
