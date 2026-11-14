from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError


def test_order_timing_normalizes_m1_target_and_hides_correlation() -> None:
    from ebinex_sdk import OrderTiming

    timing = OrderTiming(
        signal_id="private-signal",
        entry_at=datetime(2026, 11, 14, 10, 1, tzinfo=timezone(timedelta(hours=-3))),
    )
    assert timing.entry_at == datetime(2026, 11, 14, 13, 1, tzinfo=UTC)
    assert timing.entry_at.tzinfo is UTC
    assert "private-signal" not in repr(timing)
    with pytest.raises(ValidationError):
        timing.signal_id = "changed"


@pytest.mark.parametrize(
    "entry_at",
    [datetime(2026, 11, 14, 10, 1), datetime(2026, 11, 14, 10, 1, 1, tzinfo=UTC)],
)
def test_order_timing_rejects_naive_and_unaligned_target(entry_at: datetime) -> None:
    from ebinex_sdk import OrderTiming

    with pytest.raises(ValidationError):
        OrderTiming(signal_id="private-signal", entry_at=entry_at)


def test_order_timing_rejects_empty_identity() -> None:
    from ebinex_sdk import OrderTiming

    target = datetime(2026, 11, 14, 13, 1, tzinfo=UTC)
    with pytest.raises(ValidationError):
        OrderTiming(signal_id=" ", entry_at=target)


def test_configuration_accepts_explicit_positive_limits() -> None:
    from ebinex_sdk import ClientConfig

    config = ClientConfig(
        asset_cache_ttl=11,
        balance_cache_ttl=12,
        clock_sample_ttl=13,
        transport_budget=2,
        clock_uncertainty_budget=0.1,
        entry_cutoff=6,
        max_pending_signals=2,
        event_queue_size=3,
        auth_retry_limit=4,
        retry_initial_delay=0.1,
        retry_max_delay=3,
        retry_jitter=0.2,
    )
    assert config.asset_cache_ttl == 11
    assert config.max_pending_signals == 2


def test_correlation_rejects_blank_identifiers() -> None:
    from ebinex_sdk import OrderCorrelation

    for values in (
        {"signal_id": " ", "client_order_id": "valid"},
        {"signal_id": "valid", "client_order_id": "\t"},
    ):
        with pytest.raises(ValidationError):
            OrderCorrelation(**values)


@pytest.mark.parametrize(
    "requirement",
    [
        "authenticated",
        "test_account_confirmed",
        "stomp_connected",
        "heartbeat_ready",
        "clock_ready",
        "subscriptions_ready",
        "handshake_ready",
        "reconciliation_ready",
        "journal_available",
        "proof_available",
    ],
)
def test_readiness_requires_every_execution_gate(requirement: str) -> None:
    from ebinex_sdk import ConnectionState, ReadinessSnapshot

    flags = {
        "authenticated": True,
        "test_account_confirmed": True,
        "stomp_connected": True,
        "heartbeat_ready": True,
        "clock_ready": True,
        "subscriptions_ready": True,
        "handshake_ready": True,
        "reconciliation_ready": True,
        "journal_available": True,
        "proof_available": True,
    }
    ready = ReadinessSnapshot(state=ConnectionState.READY, **flags)
    assert ready.orders_ready
    flags[requirement] = False
    assert not ReadinessSnapshot(state=ConnectionState.READY, **flags).orders_ready


def test_clock_estimate_rejects_ambiguous_time_and_nonfinite_uncertainty() -> None:
    from ebinex_sdk import BrokerClockEstimate

    sample = datetime(2026, 11, 14, 13, 1, tzinfo=UTC)
    for values in (
        {"server_time": sample.replace(tzinfo=None)},
        {"uncertainty": float("inf")},
        {"monotonic_at": -1},
    ):
        with pytest.raises(ValidationError):
            BrokerClockEstimate(
                **{
                    "server_time": sample,
                    "sampled_at": sample,
                    "monotonic_at": 2,
                    "uncertainty": 0.1,
                    **values,
                }
            )


def test_order_correlation_and_schedule_error_preserve_order_without_repr_leaks() -> None:
    from ebinex_sdk import (
        Direction,
        Order,
        OrderCorrelation,
        OrderRequest,
        OrderScheduleMismatchError,
    )

    order = Order(
        id="broker-private",
        account_id="account-private",
        status="PENDING",
        request=OrderRequest(
            symbol="SYNTHETIC",
            direction=Direction.CALL,
            investment=Decimal("1.123456789"),
            timeframe="M1",
        ),
        correlation=OrderCorrelation(signal_id="signal-private", client_order_id="client-private"),
        raw={"token": "raw-private"},
    )
    error = OrderScheduleMismatchError(order)
    assert error.order is order
    assert order.request.investment == Decimal("1.123456789")
    for private in (
        "broker-private",
        "account-private",
        "signal-private",
        "client-private",
        "raw-private",
    ):
        assert private not in repr(order)
        assert private not in str(error)
        assert private not in repr(error)


@pytest.mark.parametrize(
    "field,value",
    [
        ("asset_cache_ttl", 0),
        ("balance_cache_ttl", float("nan")),
        ("clock_sample_ttl", float("inf")),
        ("transport_budget", -1),
        ("clock_uncertainty_budget", 0),
        ("entry_cutoff", 4.99),
        ("max_pending_signals", 0),
        ("event_queue_size", 0),
        ("auth_retry_limit", 0),
        ("retry_initial_delay", 0),
        ("retry_max_delay", float("inf")),
        ("retry_jitter", -1),
    ],
)
def test_session_configuration_rejects_unsafe_limits(field: str, value: float) -> None:
    from ebinex_sdk import ClientConfig

    with pytest.raises(ValidationError):
        ClientConfig(**{field: value})


def test_storage_options_separate_authentication_and_journal(tmp_path: Path) -> None:
    from ebinex_sdk import AuthPersistenceConfig, ClientConfig, ProtectedStorageConfig

    with pytest.raises(ValidationError):
        AuthPersistenceConfig(enabled=True)
    with pytest.raises(ValidationError):
        ProtectedStorageConfig(data_directory=tmp_path, key_file=tmp_path / "keys" / "key")
    storage = ProtectedStorageConfig(data_directory=tmp_path / "data", key_file=tmp_path / "key")
    config = ClientConfig(auth_persistence=AuthPersistenceConfig(enabled=True, storage=storage))
    assert config.order_journal.storage is None
    assert not (tmp_path / "data").exists()


def test_configuration_rejects_inverted_retry_budget() -> None:
    from ebinex_sdk import ClientConfig

    with pytest.raises(ValidationError):
        ClientConfig(retry_initial_delay=2, retry_max_delay=1)


async def test_shared_context_keeps_token_separate_from_stomp_and_requires_journal() -> None:
    from ebinex_sdk import Account, AccountEnvironment, ConnectionState, EbinexClient, Session

    client = EbinexClient()
    context = client._context
    for service in (client.auth, client.accounts, client.market, client.orders):
        assert service._context is context
    context.session = Session(access_token="synthetic-token")
    context.account = Account(id="private-account", environment=AccountEnvironment.TEST)
    assert not client.is_connected
    context.stomp_connected = True
    assert client.is_connected
    context.heartbeat_ready = context.clock_ready = context.subscriptions_ready = True
    context.handshake_ready = context.reconciliation_ready = context.proof_available = True
    context.state = ConnectionState.READY
    snapshot = client.readiness
    assert not snapshot.orders_ready
    assert "journal_unavailable" in snapshot.reasons
    assert "private-account" not in repr(snapshot)
    with pytest.raises(AttributeError):
        client.readiness = snapshot
    await client.disconnect()
    assert not client.is_connected
    assert not client.readiness.orders_ready


def test_context_readiness_rejects_expired_session_with_injected_clock() -> None:
    from ebinex_sdk import EbinexClient, Session

    class FixedClock:
        def utcnow(self) -> datetime:
            return datetime(2026, 11, 14, 13, 1, tzinfo=UTC)

        def monotonic(self) -> float:
            return 10

    client = EbinexClient(clock=FixedClock())
    client._context.session = Session(
        access_token="synthetic-token",
        expires_at=datetime(2026, 11, 14, 13, 1, tzinfo=UTC),
    )
    assert not client.readiness.authenticated
    assert "authentication_required" in client.readiness.reasons


async def test_injected_transport_is_not_used_by_constructor_and_closed_on_disconnect() -> None:
    from ebinex_sdk import EbinexClient

    class OfflineTransport:
        closed = False

        async def request(self, *args: object, **kwargs: object) -> object:
            pytest.fail("Construction must not perform HTTP I/O")

        async def close(self) -> None:
            self.closed = True

    transport = OfflineTransport()
    client = EbinexClient(http=transport)
    assert not transport.closed
    await client.disconnect()
    assert transport.closed
