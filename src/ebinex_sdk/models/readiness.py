from enum import StrEnum

from pydantic import AwareDatetime, Field, computed_field

from ebinex_sdk.models.base import SDKModel


class ConnectionState(StrEnum):
    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    SYNCING = "SYNCING"
    READY = "READY"
    RECOVERING = "RECOVERING"
    AUTH_REQUIRED = "AUTH_REQUIRED"
    CLOSED = "CLOSED"


class BrokerClockEstimate(SDKModel):
    server_time: AwareDatetime
    sampled_at: AwareDatetime
    monotonic_at: float = Field(ge=0, allow_inf_nan=False)
    uncertainty: float = Field(ge=0, allow_inf_nan=False)


class ReadinessSnapshot(SDKModel):
    state: ConnectionState = ConnectionState.DISCONNECTED
    generation: int = Field(default=0, ge=0)
    authenticated: bool = False
    test_account_confirmed: bool = False
    stomp_connected: bool = False
    heartbeat_ready: bool = False
    clock_ready: bool = False
    subscriptions_ready: bool = False
    handshake_ready: bool = False
    reconciliation_ready: bool = False
    journal_available: bool = False
    proof_available: bool = False
    authorization_ready: bool = False

    @computed_field  # type: ignore[prop-decorator]
    @property
    def reasons(self) -> tuple[str, ...]:
        requirements = (
            (self.authenticated, "authentication_required"),
            (self.test_account_confirmed, "test_account_required"),
            (self.stomp_connected, "stomp_disconnected"),
            (self.heartbeat_ready, "heartbeat_unavailable"),
            (self.clock_ready, "clock_unavailable"),
            (self.subscriptions_ready, "subscriptions_unconfirmed"),
            (self.handshake_ready, "handshake_unconfirmed"),
            (self.reconciliation_ready, "reconciliation_required"),
            (self.journal_available, "journal_unavailable"),
            (self.authorization_ready or self.proof_available, "proof_unavailable"),
        )
        reasons = tuple(reason for satisfied, reason in requirements if not satisfied)
        if self.state != ConnectionState.READY:
            reasons += ("session_not_ready",)
        return reasons

    @computed_field  # type: ignore[prop-decorator]
    @property
    def orders_ready(self) -> bool:
        return not self.reasons
