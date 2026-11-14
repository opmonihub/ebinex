"""Explicit, immutable persisted schemas: no passwords, pickle, or raw payloads."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, model_validator

from ebinex_sdk.models.order import Order, OrderRequest
from ebinex_sdk.models.session import Session


class _Record(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class StorageBinding(_Record):
    identity: str = Field(min_length=1, repr=False)
    account_id: str = Field(min_length=1, repr=False)
    environment: Literal["TEST"] = "TEST"


class StoredSession(_Record):
    binding: StorageBinding = Field(repr=False)
    session: Session = Field(repr=False)


class JournalEntry(_Record):
    model_config = ConfigDict(revalidate_instances="always")
    signal_id: str = Field(min_length=1, repr=False)
    client_order_id: str = Field(min_length=1, repr=False)
    intent_hash: str = Field(pattern=r"^[a-f0-9]{64}$", repr=False)
    state: Literal["INTENDED", "DISPATCHING", "UNKNOWN", "NOT_SENT", "ACCEPTED", "TERMINAL"]
    request: OrderRequest = Field(repr=False)
    intended_entry_at: AwareDatetime
    generation: int = Field(ge=0)
    broker_order_id: str | None = Field(default=None, repr=False)
    accepted_entry_at: AwareDatetime | None = None
    accepted_duration: int | None = Field(default=None, gt=0)
    order_snapshot: Order | None = Field(default=None, repr=False)

    @model_validator(mode="after")
    def snapshot_matches_attempt(self) -> "JournalEntry":
        snapshot = self.order_snapshot
        if snapshot is None:
            return self  # Existing v1 records remain readable and are reconciled conservatively.
        terminal = snapshot.status in {"WIN", "LOSE", "REFUNDED", "CANCELED"}
        if (
            snapshot.raw
            or snapshot.client_order_id != self.client_order_id
            or snapshot.id != self.broker_order_id
            or snapshot.request != self.request
            or snapshot.intended_entry_at != self.intended_entry_at
            or (self.state == "TERMINAL" and not terminal)
            or (self.state == "ACCEPTED" and terminal)
            or self.state not in {"ACCEPTED", "TERMINAL"}
        ):
            raise ValueError("Journal snapshot does not match its attempt")
        return self


class _SessionPayload(_Record):
    access_token: SecretStr = Field(repr=False)


class _Envelope(_Record):
    version: Literal[1] = 1
    namespace: Literal["auth", "journal"]
    record_id: str = Field(repr=False)
    binding: StorageBinding = Field(repr=False)
    expires_at: AwareDatetime | None = None
    payload: _SessionPayload | JournalEntry = Field(repr=False)


class _JournalEnvelope(_Record):
    version: Literal[1] = 1
    namespace: Literal["journal"] = "journal"
    binding: StorageBinding = Field(repr=False)
    expires_at: None = None
    entries: tuple[JournalEntry, ...] = Field(default=(), repr=False)

    @model_validator(mode="after")
    def snapshot_account_matches_binding(self) -> "_JournalEnvelope":
        if any(
            entry.order_snapshot is not None
            and entry.order_snapshot.account_id != self.binding.account_id
            for entry in self.entries
        ):
            raise ValueError("Journal snapshot account does not match its binding")
        return self


class _StoreMetadata(_Record):
    version: Literal[1] = 1
    journal_files: tuple[str, ...] = Field(default=(), repr=False)
