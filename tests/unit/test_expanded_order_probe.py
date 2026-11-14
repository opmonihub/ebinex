"""Offline-only limits for explicitly experimental M5/M15 diagnostic publication."""

import asyncio
import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_broker_clock import FakeClock
from test_session_restore import binding, config

from ebinex_sdk import ClientConfig, Order, OrderRequest
from ebinex_sdk._broker_clock import BrokerClock
from ebinex_sdk._realtime import ReceivedEvent
from ebinex_sdk.exceptions import OrderDeadlineError
from ebinex_sdk.models import Direction
from ebinex_sdk.storage import JournalEntry, ProtectedStore
from tools import native_demo_order_probe as probe


@pytest.mark.parametrize("frame", ["M5", "M15"])
def test_preview_is_offline_and_records_exact_one_order_scope(tmp_path: Path, frame: str) -> None:
    report = tmp_path / "report.json"
    result = subprocess.run(
        [
            sys.executable,
            "tools/native_demo_order_probe.py",
            "--preview",
            "--live-demo-order",
            "--allow-unverified-order-contract",
            "--environment",
            "TEST",
            "--symbol",
            "CRXUSDT",
            "--timeframe",
            frame,
            "--mode",
            "OPTION",
            "--investment",
            "1",
            "--max-orders",
            "1",
            "--data-directory",
            str(tmp_path / "data"),
            "--key-file",
            str(tmp_path / "key"),
            "--report",
            str(report),
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert (data["environment"], data["symbol"], data["timeframe"]) == ("TEST", "CRXUSDT", frame)
    assert data["investment"] == data["max_orders"] == 1
    assert not data["native_test_confirmed"] and not data["transport_send_invoked"]
    assert not (tmp_path / "data").exists() and not (tmp_path / "key").exists()
    assert "Email" not in result.stderr


@pytest.mark.parametrize("frame,target", [("M5", 5), ("M15", 15)])
def test_expanded_deadline_uses_server_candle_boundary_and_monotonic_budget(
    frame: str, target: int
) -> None:
    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 10, 1, 10, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    deadline = broker.deadline(timeframe=frame)
    assert deadline.entry_at == datetime(2026, 11, 14, 10, target, tzinfo=UTC)
    previous = deadline.remaining(clock)
    clock.advance(1)
    assert deadline.remaining(clock) == pytest.approx(previous - 1)
    clock.wall += timedelta(hours=3)
    assert deadline.remaining(clock) == pytest.approx(previous - 1)
    assert not broker.ready


@pytest.mark.parametrize("frame", ["M5", "M15"])
def test_boundary_uncertainty_blocks_expanded_target(frame: str) -> None:
    clock = FakeClock()
    broker = BrokerClock(ClientConfig(), clock)
    broker.record_sample(
        datetime(2026, 11, 14, 9, 59, 59, 900000, tzinfo=UTC),
        sent_at=100,
        received_at=100.4,
        wall_received_at=clock.wall,
    )
    with pytest.raises(OrderDeadlineError):
        broker.deadline(timeframe=frame)


@pytest.mark.parametrize(
    "change",
    [
        {"environment": "REAL"},
        {"symbol": "BTCUSDX"},
        {"timeframe": "H1"},
        {"mode": "RETRACTION_DURATION"},
        {"investment": Decimal(2)},
        {"max_orders": 2},
        {"max_orders": True},
    ],
)
def test_expanded_scope_refuses_any_unapproved_dimension(change: dict[str, object]) -> None:
    with pytest.raises(probe.ProbeBlocked):
        probe.ProbeScope(**{"symbol": "CRXUSDT", "timeframe": "M5", **change})


@pytest.mark.parametrize("frame", ["M5", "M15"])
def test_diagnostic_wire_has_own_frame_target_and_explicit_unverified_authorization(
    frame: str,
) -> None:
    scope = probe.ProbeScope(symbol="CRXUSDT", timeframe=frame)
    entry_at = datetime(2026, 11, 14, 15, 45, tzinfo=UTC)
    payload = probe.build_diagnostic_payload(
        scope,
        account_id="synthetic-account",
        client_order_id="synthetic-client",
        entry_at=entry_at,
        price=Decimal("106.7756"),
        asset="USDT",
    )
    assert payload["candleTimeFrame"] == frame and payload["symbol"] == "CRXUSDT"
    assert payload["candleEndTime"] == int(
        (entry_at + timedelta(minutes=int(frame[1:]))).timestamp() * 1000
    )
    assert payload["invest"] == "1" and "interactionProof" not in payload
    with pytest.raises(probe.ProbeBlocked):
        probe.build_diagnostic_payload(
            scope,
            account_id="synthetic-account",
            client_order_id="synthetic-client",
            entry_at=entry_at + timedelta(minutes=1),
            price=Decimal("106.7756"),
            asset="USDT",
        )


@pytest.mark.parametrize("frame", ["M5", "M15"])
@pytest.mark.parametrize("change", ["scope", "expired", "missing", "closed", "inactive", "frame"])
def test_preflight_revalidates_refreshed_inventory(frame: str, change: str) -> None:
    scope = probe.ProbeScope(symbol="CRXUSDT", timeframe=frame)
    mode = SimpleNamespace(status="ACTIVE", timeframes=(frame,))
    asset = SimpleNamespace(symbol="CRXUSDT", market_status="OPEN", modes={"OPTION": mode})
    market = SimpleNamespace(
        _cache=(asset,), _cache_scope="current", _scope=lambda: ("current",), _expires_at=100.0
    )
    probe.validate_eligibility(market, scope, 1.0)
    if change == "scope":
        market._cache_scope = "obsolete"
    elif change == "expired":
        market._expires_at = 1.0
    elif change == "missing":
        market._cache = None
    elif change == "closed":
        asset.market_status = "CLOSED"
    elif change == "inactive":
        mode.status = "INACTIVE"
    else:
        mode.timeframes = ("M1",)
    with pytest.raises(probe.ProbeBlocked):
        probe.validate_eligibility(market, scope, 1.0)


@pytest.mark.parametrize("frame", ["M5", "M15"])
@pytest.mark.parametrize("cancelled", [False, True])
async def test_expanded_ambiguous_attempt_survives_reopen_without_retry(
    tmp_path: Path, frame: str, cancelled: bool
) -> None:
    settings = config(tmp_path).auth_persistence.storage
    assert settings is not None
    store = ProtectedStore(settings)
    await store.open()
    attempt = JournalEntry(
        signal_id="synthetic-" + frame,
        client_order_id="synthetic-client",
        intent_hash="a" * 64,
        state="INTENDED",
        generation=1,
        intended_entry_at=datetime(2026, 11, 14, 15, 45, tzinfo=UTC),
        request=OrderRequest(
            symbol="CRXUSDT", direction=Direction.CALL, investment="1", timeframe=frame
        ),
    )
    sends = []

    class Transport:
        async def send(self, message: str) -> None:
            sends.append(json.loads(message))
            durable = await store.read_journal(binding(), attempt.signal_id)
            assert durable is not None and durable.state == "DISPATCHING"
            if cancelled:
                raise asyncio.CancelledError
            raise OSError("synthetic-ambiguous")

    try:
        with pytest.raises(asyncio.CancelledError if cancelled else OSError):
            await probe.dispatch_once(store, binding(), attempt, {}, Transport(), lambda: None)
        durable = await store.read_journal(binding(), attempt.signal_id)
        assert durable is not None and durable.state == "UNKNOWN"
    finally:
        await store.close()
    await store.open()
    try:
        with pytest.raises(probe.ProbeBlocked):
            await probe.dispatch_once(store, binding(), attempt, {}, Transport(), lambda: None)
        assert len(sends) == 1
    finally:
        await store.close()


@pytest.mark.parametrize("frame", ["M5", "M15"])
@pytest.mark.parametrize("state", ["INTENDED", "DISPATCHING", "UNKNOWN"])
async def test_expanded_crash_checkpoint_never_republishes(
    tmp_path: Path, frame: str, state: str
) -> None:
    settings = config(tmp_path).auth_persistence.storage
    assert settings is not None
    store = ProtectedStore(settings)
    attempt = JournalEntry(
        signal_id="synthetic-crash",
        client_order_id="synthetic-client",
        intent_hash="c" * 64,
        generation=1,
        state=state,
        intended_entry_at=datetime(2026, 11, 14, 15, 45, tzinfo=UTC),
        request=OrderRequest(
            symbol="CRXUSDT", direction=Direction.CALL, investment="1", timeframe=frame
        ),
    )
    await store.open()
    await store.write_journal(binding(), attempt)
    await store.close()
    await store.open()

    class Transport:
        async def send(self, message: str) -> None:
            raise AssertionError("A persisted crash checkpoint must not publish bytes")

    try:
        with pytest.raises(probe.ProbeBlocked):
            await probe.dispatch_once(store, binding(), attempt, {}, Transport(), lambda: None)
        assert await store.read_journal(binding(), attempt.signal_id) == attempt
    finally:
        await store.close()


@pytest.mark.parametrize("frame", ["M5", "M15"])
@pytest.mark.parametrize("divergence", ["duplicate", "history"])
async def test_no_later_observation_can_erase_a_known_schedule_divergence(
    tmp_path: Path, frame: str, divergence: str
) -> None:
    settings = config(tmp_path).auth_persistence.storage
    assert settings is not None
    store = ProtectedStore(settings)
    await store.open()
    start = datetime(2026, 11, 14, 15, 45, tzinfo=UTC)
    duration = probe.OPTION_DURATION[frame]
    request = OrderRequest(
        symbol="CRXUSDT", timeframe=frame, direction=Direction.CALL, investment="1"
    )
    attempt = JournalEntry(
        signal_id="synthetic-signal",
        client_order_id="synthetic-client",
        intent_hash="b" * 64,
        generation=1,
        state="INTENDED",
        request=request,
        intended_entry_at=start,
    )
    queue: asyncio.Queue[ReceivedEvent] = asyncio.Queue()
    for offset in (0, 60 if divergence == "duplicate" else 0):
        queue.put_nowait(
            ReceivedEvent(
                "/user/topic/execute",
                json.dumps(
                    {
                        "id": "synthetic-broker",
                        "clientOrderId": attempt.client_order_id,
                        "accountId": binding().account_id,
                        "symbol": "CRXUSDT",
                        "environment": "TEST",
                        "binaryOrderType": "OPTION",
                        "candleTimeFrame": frame,
                        "direction": "BULL",
                        "invest": 1,
                        "status": "WIN",
                        "candleStartTime": (start + timedelta(seconds=offset)).isoformat(),
                        "candleEndTime": (start + timedelta(seconds=duration + offset)).isoformat(),
                    }
                ),
                1,
            )
        )
    calls = 0
    elapsed = 0.0

    async def reconcile(**kwargs: object) -> SimpleNamespace:
        nonlocal calls, elapsed
        calls += 1
        elapsed = calls * 6.0
        offset = 60 if calls == 1 and divergence == "history" else 0
        return SimpleNamespace(
            order=Order(
                id="synthetic-broker",
                client_order_id=attempt.client_order_id,
                account_id=binding().account_id,
                status="PENDING" if calls == 1 else "WIN",
                request=request,
                accepted_entry_at=start + timedelta(seconds=offset),
                accepted_duration=duration,
            )
        )

    client = SimpleNamespace(
        _context=SimpleNamespace(clock=SimpleNamespace(monotonic=lambda: elapsed)),
        orders=SimpleNamespace(reconcile=reconcile),
    )
    report: dict[str, object] = {}
    try:
        await probe._observe_attempt(client, store, binding(), attempt, queue, report)
        assert calls == 2
        assert report.get("target_mismatch") is True
        assert report["native_test_confirmed"] is False
    finally:
        await store.close()
